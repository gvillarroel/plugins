# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright>=1.51,<2"]
# ///
"""Check the offline architecture stage at every exported frame before encoding."""
import argparse
import json
import os
from pathlib import Path

from playwright.sync_api import Error as BrowserError, sync_playwright


def inspect(project):
    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(executable_path=os.environ.get("LINE_WORLD_BROWSER"))
        except BrowserError as error:
            if os.name != "nt" or "Executable doesn't exist" not in str(error):
                raise
            browser = pw.chromium.launch(channel="msedge")
        try:
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto((project / "stage.html").resolve().as_uri())
            if errors:
                raise ValueError(str(errors))
            page.evaluate("() => window.ready")
            report = page.evaluate("""() => {
              const result={ok:true,frames,checked:0,palette:decision,issues:[],samples:[],
                            minType:Infinity,minContrast:21,arrows:0};
              const errors=new Set();
              const capture=f=>{paint(f);return sheet.toDataURL()};
              const before=Math.round(frames*.39), first=capture(before);
              capture(frames-1);capture(0);
              result.seek=first===capture(before);
              const heads=new Set(scenes.flatMap(s=>s.steps.flatMap(k=>[k.start,Math.floor((k.start+k.end)/2),k.end-1])));
              for (let f=0;f<frames;f++){
                const current=paint(f);
                result.checked++;
                if(heads.has(f))result.samples.push(current);
                result.minType=Math.min(result.minType,current.minType);
                result.minContrast=Math.min(result.minContrast,current.minContrast);
                result.arrows+=current.arrows;
                for(const issue of current.issues) {
                  const key=current.scene+" "+issue;
                  if(!errors.has(key))result.issues.push({frame:f,scene:current.scene,issue});
                  errors.add(key);
                }
              }
              result.ok=result.seek&&result.issues.length===0;
              return result;
            }""")
            report["browserErrors"] = errors
            report["ok"] = report["ok"] and not errors
            return report
        finally:
            browser.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    try:
        report = inspect(args.project)
    except (ValueError, BrowserError, OSError) as error:
        report = {"ok": False, "issues": [str(error)]}
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"ok": report["ok"], "issues": report["issues"][:12], "report": str(args.report)}))
    return 0 if report["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
