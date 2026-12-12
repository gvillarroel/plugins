// Mount in a dedicated, positioned slot. The host owns layout and time.
export async function mountOneBit(slot, { src, meta, start = 0, end = Infinity, alt }) {
  if (meta?.schema !== "one-bit-layer/v1" ||
      !["deck", "intro", "scene", "element"].includes(meta.scope) || !meta.target) {
    throw new TypeError("Expected one-bit-layer/v1 metadata and a target.");
  }
  if (!Number.isFinite(start) || start < 0 || !(Number.isFinite(end) || end === Infinity) || end <= start) {
    throw new RangeError("Expected a positive visibility interval.");
  }
  const image = new Image();
  image.alt = alt ?? (meta.scope === "deck" ? "" : meta.title);
  image.src = src;
  image.style.cssText = "display:none;width:100%;height:100%;object-fit:contain;image-rendering:pixelated;pointer-events:none";
  await image.decode();
  if (image.naturalWidth !== meta.width || image.naturalHeight !== meta.height) {
    throw new Error("Layer dimensions disagree with the manifest.");
  }
  slot.append(image);
  return {
    image,
    seek({ scene, element, seconds = 0 } = {}) {
      const match = meta.scope === "deck" ||
        (meta.scope === "element" ? element : scene) === meta.target;
      const visible = match && Number.isFinite(seconds) && seconds >= start && seconds < end;
      image.style.display = visible ? "block" : "none";
      return visible;
    },
    dispose() { image.remove(); }
  };
}
