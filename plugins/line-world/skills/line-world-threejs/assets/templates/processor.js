// Simplified component relationships, not a model of any specific product.
function processor({THREE,root,palette:p,box,cylinder,vertical}) {
  const parts = Array.from({length:3}, () => new THREE.Group());
  const [sink,chip,board] = parts;
  root.add(...parts);
  box(board,[4.6,.16,3.7],[0,0,0],p.secondary);
  box(board,[2.55,.12,2.16],[0,.14,0],p.ink);
  box(board,[2.29,.04,1.95],[0,.22,0],p.muted);
  for (const side of [-1,1]) {
    // Mounting holes with annular pads and a row of modules on either side.
    for (const end of [-1,1]) {
      const pos=[side*2.04,.085,end*1.6];
      cylinder(board,.134,.012,pos,p.line);
      cylinder(board,.075,.019,pos,p.ink);
    }
    for (let j=-1;j<=1;j++) {
      box(board,[.47,.14,.65],[1.83*side,.15,j*.87],p.ink);
      for (const sign of [-1,1]) for(let k=-2;k<=2;k++)
        box(board,[.105,.044,.055],[1.83*side+.28*sign,.112,j*.87+k*.121],p.line);
    }
    for(let i=-6;i<=6;i++) {
      const x=i*.19, z=side*1.3;
      box(board,[.028,.013,.48],[x,.09,z],p.line);
      box(board,[.028,.013,.24],[x+.08,.09,z+side*.315],p.line).rotation.y=side*.75;
      cylinder(board,.047,.02,[x+.16,.096,z+side*.407],p.quiet);
    }
  }
  // Contact face under the processor, red package and exposed central die.
  box(chip,[2.28,.15,1.93],[0,0,0],p.primary);
  box(chip,[1.66,.09,1.35],[0,.12,0],p.primaryDark);
  box(chip,[1.39,.065,1.08],[0,.194,0],p.primary);
  for (let i=-5;i<=5;i++) for(const side of [-1,1]) {
    box(chip,[.088,.027,.122],[i*.174,.079,.839*side],p.quiet);
    box(chip,[.058,.063,.104],[i*.174,-.098,.8*side],p.line);
  }
  // Uniform fin spacing and a continuous thermal contact surface.
  box(sink,[2.84,.16,2.36],[0,0,0],p.line);
  for(let i=-6;i<=6;i++) box(sink,[.095,.74,2.31],[i*.216,.45,0],p.quiet);
  for(const side of [-1,1]) {
    box(sink,[.14,.086,1.71],[side*1.475,0,0],p.muted);
    for(const z of [-.72,.72]) cylinder(sink,.079,.032,[side*1.475,.058,z],p.ink);
  }
  function pose(u) {
    const smooth = t => t*t*(3-2*t);
    const lift = smooth(Math.min(1,u*1.34));
    const spread = smooth(Math.max(0,(u-.25)/.75));
    board.position.y=-.59-(vertical?4.6:1.41)*spread;
    chip.position.y=-.22+.22*spread;
    sink.position.y=.09+(vertical?4.9:1.76)*lift;
  }
  return {parts,pose};
}
