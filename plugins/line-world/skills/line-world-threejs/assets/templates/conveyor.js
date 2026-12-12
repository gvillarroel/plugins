// A stop-and-scan line. The station anchors stay put while the parcel moves.
function conveyor({THREE, root, palette, box, cylinder}) {
  const {ink, surface, quiet, line, muted, primary, secondary, tertiary} = palette;
  function group(parent, name, x = 0, y = 0, z = 0) {
    const node = new THREE.Group();
    node.name = name;
    node.position.set(x, y, z);
    parent.add(node);
    return node;
  }

  const travel = 2.9;
  const intake = group(root, 'intake', -travel);
  const reader = group(root, 'reader');
  const outlet = group(root, 'outlet', travel);
  const parts = [intake, reader, outlet];
  const bed = group(root, 'roller-bed');
  const radius = 0.165;
  const deck = -0.29;

  // The dark well makes the spaces between the individual rollers visible.
  box(bed, [7.94, 0.13, 1.98], [0, -0.67, 0], ink);
  for (const z of [-1.045, 1.045]) {
    box(bed, [8, 0.38, 0.14], [0, -0.52, z], ink);
    for (const x of [-3.53, 0, 3.53]) {
      box(bed, [0.23, 0.71, 0.19], [x, -1.065, z], muted);
      box(bed, [0.46, 0.10, 0.35], [x, -1.47, z], ink);
    }
  }
  const rollers = [];
  for (let i = 0; i < 22; i++) {
    const shaft = group(bed, 'roller-' + i, (i - 10.5) * 0.36, deck - radius);
    cylinder(shaft, radius, 1.96, [0, 0, 0], quiet).rotation.x = Math.PI / 2;
    // A narrow indexing stripe makes rotation visible even on a smooth cylinder.
    box(shaft, [0.032, 0.005, 1.93], [0, radius - 0.002, 0], muted);
    rollers.push(shaft);
  }

  // Flared guides at entry, a transverse bumper and a beacon at delivery.
  for (const sign of [-1, 1]) {
    box(intake, [2.08, 0.25, 0.10], [0, -0.205, sign * 1.005], secondary)
      .rotation.y = sign * 0.09;
    if (tertiary === quiet) {
      // Outline the pale exit guide against the rollers and light backgrounds.
      box(outlet, [1.96, 0.035, 0.125], [0.07, -0.095, sign * 1.025], ink);
    }
    box(outlet, [1.96, 0.23, 0.12], [0.07, -0.215, sign * 1.025], tertiary);
  }
  box(outlet, [0.15, 0.55, 2.19], [1.015, -0.055, 0], ink);
  box(outlet, [0.09, 0.27, 1.78], [0.895, -0.07, 0], muted);
  cylinder(outlet, 0.068, 0.61, [1.005, 0.515, -0.94], ink);
  cylinder(outlet, 0.127, 0.22, [1.005, 0.93, -0.94], muted);
  const received = cylinder(outlet, 0.131, 0.228, [1.005, 0.93, -0.94], tertiary===quiet?primary:tertiary);
  for (const part of [intake, outlet]) {
    for (const x of [-0.15, 0.15]) {
      for (const sign of [-1, 1]) {
        box(part, [0.17, 0.056, 0.012], [x, -0.52 + sign * 0.047, 1.12], surface)
          .rotation.z = -sign * 0.65;
      }
    }
  }

  // A rigid reader bridge clears the top of the closed carton.
  for (const z of [-1.045, 1.045]) {
    box(reader, [0.29, 1.68, 0.21], [0, 0.51, z], muted);
    box(reader, [0.48, 0.22, 0.32], [0, -0.27, z], ink);
  }
  box(reader, [0.60, 0.32, 2.41], [0, 1.37, 0], ink);
  box(reader, [0.43, 0.14, 1.33], [0, 1.14, 0], muted);
  box(reader, [0.15, 0.036, 0.89], [0, 1.053, 0], ink);
  const indicator = box(reader, [0.39, 0.106, 0.016], [0, 1.37, 1.209], primary);

  const parcel = group(root, 'parcel');
  const top = deck + 1.10;
  box(parcel, [1.50, 1.10, 1.46], [0, deck + 0.55, 0], primary);
  box(parcel, [0.225, 0.012, 1.48], [-0.46, top + 0.006, 0], quiet);
  for (const z of [-0.735, 0.735]) {
    box(parcel, [0.225, 1.10, 0.01], [-0.46, deck + 0.55, z], quiet);
  }
  box(parcel, [0.77, 0.012, 0.83], [0.175, top + 0.006, 0], surface);
  box(parcel, [0.48, 0.34, 0.01], [0.29, 0.45, 0.735], surface);
  for (const [x, width] of [[-0.105, 0.04], [-0.02, 0.06], [0.07, 0.022],
                             [0.15, 0.05], [0.24, 0.026], [0.33, 0.068], [0.435, 0.028]]) {
    box(parcel, [width, 0.005, 0.53], [x, top + 0.014, 0], ink);
  }
  for (const y of [0.50, 0.40]) {
    box(parcel, [0.31, 0.032, 0.008], [0.29, y, 0.744], ink);
  }
  const stripe = box(reader, [0.056, 0.01, 0.77], [0, top + 0.023, 0], primary);
  const ease = value => {
    const t = Math.min(1, Math.max(0, value));
    return t * t * (3 - 2 * t);
  };
  function pose(u) {
    const advance = ease(u / 0.4) + ease((u - 0.6) / 0.4);
    const displacement = travel * advance;
    parcel.position.x = displacement - travel;
    // The top of a roller travels in +X at the speed of the parcel.
    for (const shaft of rollers) shaft.rotation.z = -displacement / radius;
    indicator.visible = stripe.visible = u >= 0.4 && u < 0.6;
    stripe.position.x = -0.16 + 0.67 * ease((u - 0.4) / 0.2);
    received.visible = u >= 0.94;
  }
  pose(0);
  return {parts, pose};
}
