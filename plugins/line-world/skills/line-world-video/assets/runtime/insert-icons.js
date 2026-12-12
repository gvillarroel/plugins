/* Original 24-unit outlines. The supplied point is the center of the icon. */
(() => {
  "use strict";

  const outlines = {
    person: "M16 6.7a4 4 0 1 1-8 0a4 4 0 1 1 8 0Z " +
      "M3.8 21v-1.4C3.8 15.8 7.7 13.8 12 13.8S20.2 15.8 20.2 19.6V21Z",
    group: "M15.4 8.8a3.4 3.4 0 1 1-6.8 0a3.4 3.4 0 1 1 6.8 0Z " +
      "M5.5 20.5C5.5 17 8.2 15 12 15S18.5 17 18.5 20.5Z " +
      "M6.8 4a3.1 3.1 0 1 0-.7 6.1M6.2 12.8C3.6 13.1 2 14.8 2 17.6 " +
      "M17.2 4a3.1 3.1 0 1 1 .7 6.1M17.8 12.8C20.4 13.1 22 14.8 22 17.6",
    package: "M12 2 21 6.7V17L12 22 3 17V6.7Z " +
      "M3 6.7 12 11.5 21 6.7M12 11.5V22M7.5 4.4 16.5 9.1V13",
    cart: "M2 3.5H5L7.9 16.1H19M5.7 6.5H22L19.7 13.2H7.2 " +
      "M10.4 20a1.5 1.5 0 1 1-3 0a1.5 1.5 0 1 1 3 0Z " +
      "M20 20a1.5 1.5 0 1 1-3 0a1.5 1.5 0 1 1 3 0Z",
    search: "M17.4 10a7.4 7.4 0 1 1-14.8 0a7.4 7.4 0 1 1 14.8 0Z " +
      "M15.25 15.25 21.5 21.5M6.4 9.1Q7 6.9 9.1 6.4",
    check: "M21.5 11.5A9.5 9.5 0 1 1 16.4 3.6M7.1 11.6 11 15.5 21 5.5",
    clock: "M21.5 12a9.5 9.5 0 1 1-19 0a9.5 9.5 0 1 1 19 0Z " +
      "M12 6.2V12L16.6 14.7",
    document: "M5 4Q5 2.5 6.5 2.5H13.7L19 7.8V20Q19 21.5 17.5 21.5H6.5Q5 21.5 5 20Z " +
      "M13.5 2.7V8H18.8M8.5 12H15.5M8.5 16H13.3",
    server: "M4.5 3.5H19.5Q21.5 3.5 21.5 5.5V8.5Q21.5 10.5 19.5 10.5H4.5Q2.5 10.5 2.5 8.5V5.5Q2.5 3.5 4.5 3.5Z " +
      "M4.5 13.5H19.5Q21.5 13.5 21.5 15.5V18.5Q21.5 20.5 19.5 20.5H4.5Q2.5 20.5 2.5 18.5V15.5Q2.5 13.5 4.5 13.5Z " +
      "M6 7H6.1M6 17H6.1M13 7H18M13 17H18",
    database: "M20.5 6a8.5 3.5 0 1 1-17 0a8.5 3.5 0 1 1 17 0Z " +
      "M3.5 6V18a8.5 3.5 0 0 0 17 0V6M3.5 12a8.5 3.5 0 0 0 17 0",
    cloud: "M6.2 18.7a4.5 4.5 0 0 1-.4-9A6.4 6.4 0 0 1 18.3 10.8" +
      "a4 4 0 0 1-.8 7.9ZM5.8 9.7q1.4-.1 2.6.6",
    lock: "M6.7 10V7.6a5.3 5.3 0 0 1 10.6 0V10 " +
      "M6.5 10H17.5Q20 10 20 12.5V19Q20 21.5 17.5 21.5H6.5Q4 21.5 4 19V12.5Q4 10 6.5 10Z " +
      "M12 14.3V17.1",
    bell: "M12 2V4M3.5 17.5C5.7 15 5.8 13 5.8 10.5a6.2 6.5 0 0 1 12.4 0C18.2 13 18.3 15 20.5 17.5Z " +
      "M9.5 20.4q2.5 3.1 5 0",
    chart: "M2 21H22M3.2 21V14H7.4V21M9.9 21V9H14.1V21M16.6 21V3H20.8V21",
    gear: "M10 2H14L14.5 4.6 15.5 5 17.8 3.5 20.5 6.2 19 8.5 19.4 9.5 22 10V14" +
      "L19.4 14.5 19 15.5 20.5 17.8 17.8 20.5 15.5 19 14.5 19.4 14 22H10" +
      "L9.5 19.4 8.5 19 6.2 20.5 3.5 17.8 5 15.5 4.6 14.5 2 14V10" +
      "L4.6 9.5 5 8.5 3.5 6.2 6.2 3.5 8.5 5 9.5 4.6Z " +
      "M15.6 12a3.6 3.6 0 1 1-7.2 0a3.6 3.6 0 1 1 7.2 0Z",
    book: "M12 6Q8.1 3 2 4.1V18.3Q7.6 17.2 12 20Q16.4 17.2 22 18.3V4.1Q15.9 3 12 6V20 " +
      "M5.4 8.1Q7.2 8 9 8.9M15 8.9Q16.8 8 18.6 8.1",
    route: "M7.2 18.5a2.6 2.6 0 1 1-5.2 0a2.6 2.6 0 1 1 5.2 0Z " +
      "M7.2 18.5H16a3.3 3.3 0 0 0 0-6.6H8a3.3 3.3 0 0 1 0-6.6H21.5M18.5 2.3 21.5 5.3 18.5 8.3",
    delivery: "M3.8 17H2V5H14V17H8.2M14 8H18.5L22 12.5V17H20.2M14 17H15.8M14 12.5H22 " +
      "M8.2 17.5a2.2 2.2 0 1 1-4.4 0a2.2 2.2 0 1 1 4.4 0Z " +
      "M20.2 17.5a2.2 2.2 0 1 1-4.4 0a2.2 2.2 0 1 1 4.4 0Z"
  };
  const names = Object.freeze(Object.keys(outlines));
  const cache = new Map();

  function draw(ctx, id, x, y, size, color) {
    if (!names.includes(id)) throw new RangeError("Unknown insert icon: " + String(id));
    if (![x, y, size].every(Number.isFinite) || size <= 0) throw new RangeError("Invalid icon bounds");
    if (!cache.has(id)) cache.set(id, new Path2D(outlines[id]));
    ctx.save();
    try {
      ctx.translate(x - size / 2, y - size / 2);
      ctx.scale(size / 24, size / 24);
      ctx.lineWidth = 1.7;
      ctx.lineCap = ctx.lineJoin = "round";
      ctx.setLineDash([]);
      ctx.strokeStyle = color;
      ctx.stroke(cache.get(id));
    } finally {
      ctx.restore();
    }
  }

  function svg(id) {
    if (!names.includes(id)) throw new RangeError("Unknown insert icon: " + String(id));
    return '<svg xmlns="http://www.w3.org/2000/svg" width="96" height="96" viewBox="0 0 24 24">' +
      '<path fill="none" stroke="#333e48" stroke-width="1.7" stroke-linecap="round" ' +
      'stroke-linejoin="round" d="' + outlines[id] + '"/></svg>\n';
  }

  globalThis.LineWorldInsertIcons = Object.freeze({names, draw, svg});
})();
