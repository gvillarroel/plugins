import {readFile, readdir, writeFile} from "node:fs/promises";
import {build} from "esbuild";

const result = await build({entryPoints:["card.js"], outfile:"../server/card.bundle.js", bundle:true,
  minify:true, format:"iife", target:"es2022", legalComments:"inline", sourcemap:"external", metafile:true, write:false});
const bundle = result.outputFiles.find(file => file.path.endsWith(".js"));
const map = JSON.parse(result.outputFiles.find(file => file.path.endsWith(".map")).text);
const packageName = path => /(?:^|\/)node_modules\/((?:@[^/]+\/)?[^/]+)\//.exec(path)?.[1];
const notices = new Map();
function add(label, text) {
  const license = text.replaceAll("\r\n", "\n").replace(/[\t ]+$/gm, "").trim();
  const owners = notices.get(license) || [];
  owners.push(label);
  notices.set(license, owners);
}

const output = Object.entries(result.metafile.outputs).find(([name]) => name.endsWith(".bundle.js"))[1];
const names = new Set(Object.entries(output.inputs).filter(([,file]) => file.bytesInOutput)
  .map(([name]) => packageName(name)).filter(Boolean));
for (const name of [...names].sort()) {
  const dir = "node_modules/" + name;
  const {version} = JSON.parse(await readFile(dir + "/package.json", "utf8"));
  const files = (await readdir(dir)).filter(file => /^(licen[sc]e|notice|copying)(\.(txt|md))?$/i.test(file)).sort();
  if (!files.length) throw Error("Missing license for " + name);
  for (const file of files) add(name + "@" + version, await readFile(dir + "/" + file, "utf8"));
}

// The TypeScript SDK also ships prebundled code. Its published source maps
// retain the pnpm package name and version, even for libraries absent from node_modules.
const embedded = new Map();
for (const source of map.sources) {
  const pin = /\/.pnpm\/([^/]+)\/node_modules\/((?:@[^/]+\/)?[^/]+)\//.exec(source);
  if (pin) embedded.set(pin[2], pin[1].slice(pin[2].replace("/", "+").length + 1));
}
for (const [name, version] of [...embedded].sort()) {
  const file = name.replace("@", "").replace("/", "-") + "-" + version + ".txt";
  add(name + "@" + version, await readFile("notices/" + file, "utf8"));
}

const body = ["Third-party notices for the Knowledge Catalog Reader card"];
for (const [license, owners] of notices) body.push([...new Set(owners)].join("\n") + "\n\n" + license);
await writeFile(bundle.path, bundle.contents);
await writeFile("../server/NOTICES.txt", body.join("\n\n--------------------\n\n") + "\n");
