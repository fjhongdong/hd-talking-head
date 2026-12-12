// One original example made from Papercraft's actual three-dimensional paper kit.
// The host calls build once and advances the returned function with its fixed frame clock.
export function build({ THREE, kit, paper, scene, camera, renderer, brief, alpha, seconds, H }) {
  const stock = kit.paperTextures(renderer, { color: '#fff4e1', seed: 104, unitsPerTile: 5, mottle: .035 });
  kit.setPrintScale(1);
  const shape = paper.shape;
  const material = color => kit.paperMaterial({ color, map: stock.map, normalMap: stock.normalMap, normalScale: .42 });
  const add = (parent, item, x, y, z) => { item.position.set(x, y, z); parent.add(item); return item; };
  const rect = (w, h, color, paint, seed = 1) => kit.makeCard(shape.rect(w, h), {
    paper: stock, thickness: .055, edgeWidth: .045, pxPerUnit: 100, seed,
    paint: (P) => { P.fill(color); if (paint) paint(P); },
  });
  const ink = (g, text, x, y, size, color = '#513c35') => {
    g.save(); g.translate(x, y); g.scale(1, -1); g.fillStyle = color;
    g.textAlign = 'center'; g.textBaseline = 'middle';
    g.font = `900 ${size}px "PingFang SC", "Hiragino Sans GB", sans-serif`;
    g.fillText(text, 0, 0); g.restore();
  };
  const sceneRoot = new THREE.Group(); scene.add(sceneRoot);
  if (alpha) {
    scene.add(new THREE.HemisphereLight('#fff8e6', '#8e6c50', 2.0));
    const key = new THREE.DirectionalLight('#fff2dd', 2.65);
    key.position.set(-7, 11, 9);
    key.castShadow = true;
    key.shadow.mapSize.set(1024,1024);
    Object.assign(key.shadow.camera, {left:-8, right:8, top:8, bottom:-8});
    scene.add(key);
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFShadowMap;
    const fill = new THREE.DirectionalLight('#e7f6ef', .7);
    fill.position.set(7, 6, 3);
    scene.add(fill);
  }
  if (!alpha) scene.background = new THREE.Color('#b5e3ed');
  const target = alpha ? new THREE.Vector3(5.65,1.8,0) : new THREE.Vector3(0,1.42,0);
  const configureCamera = () => {
    if (alpha) {
      camera.position.set(9.7,9.35,65.8);
    } else {
      const orbit = .13*Math.sin((clock/seconds)*1.25);
      const distance = 1.28-.10*Math.min(1,clock/Math.max(.5,seconds*.35));
      camera.position.set(8.0*distance+orbit, 10.2*distance, 17.8*distance-orbit);
    }
    camera.fov = 30;
    camera.near = .1;
    if (H) H.target.copy(target);
    camera.lookAt(target); camera.updateProjectionMatrix();
  };
  let clock = 0;
  configureCamera();
  // The bounded platform exists in both modes. Its bevel and visible layers make it read as stock, not an overlay panel.
  const base = new THREE.Mesh(new THREE.BoxGeometry(6.8, .14, 3.6), material('#eed8b2'));
  add(sceneRoot, base, 0, -.09, -.4); base.castShadow=true; base.receiveShadow=true;
  const top = new THREE.Mesh(new THREE.BoxGeometry(6.67, .035, 3.47), material('#fff4e0'));
  add(sceneRoot, top, 0, .005, -.4); top.receiveShadow=true;
  // On B-roll the pavement extends beyond the portrait frame. Transparent overlays retain only the small die-cut scene.
  if (!alpha) {
    const ground = new THREE.Mesh(new THREE.BoxGeometry(30,.09,30), material('#e7d7b7'));
    add(sceneRoot, ground, 0, -.22, 0); ground.receiveShadow=true;
    for (let x=-10;x<=10;x+=1.2) for (let z=3;z<14;z+=1.0) {
      const slab = new THREE.Mesh(new THREE.BoxGeometry(1.08,.018,.84), material((Math.round(x+z)%3) ? '#d8cfbd':'#e9dbc4'));
      add(sceneRoot,slab,x+(Math.round(z)%2)*.24,-.155,z); slab.receiveShadow=true;
    }
  }
  const hinge = (child, x, y, z, size = 2) => {
    const h = kit.hinge(child, { at: new THREE.Vector3(x, y, z), open: 0, size });
    sceneRoot.add(h.group); return h;
  };
  const wallPrint = (P) => {
    P.fill('#ffe4c6');
    P.parts((g, c) => {
      g.fillStyle = c('#faeee0'); g.fillRect(-2.13, .18, 4.26, .18);
      g.fillStyle = c('#e8a786'); g.fillRect(-2.08, 2.54, 4.16, .18);
      g.fillStyle = c('#82afa2'); g.fillRect(-1.88, .77, 1.13, 1.30);
      g.fillStyle = c('#eaf6e8'); g.fillRect(-1.75, .90, .87, 1.04);
      g.fillStyle = c('#dba078'); g.fillRect(-1.87, .68, 1.13, .11);
      g.fillStyle = c('#82afa2'); g.fillRect(.77, .77, 1.13, 1.30);
      g.fillStyle = c('#eaf6e8'); g.fillRect(.90, .90, .87, 1.04);
      g.fillStyle = c('#dba078'); g.fillRect(.77, .68, 1.13, .11);
      g.fillStyle = c('#d28e72'); g.fillRect(-.62, .08, 1.24, 1.98);
      g.fillStyle = c('#65493d'); g.fillRect(-.53, .15, 1.06, 1.81);
      for (const sx of [-1.52,1.08]) {
        g.fillStyle=c('#508885'); g.fillRect(sx-.18,.98,.81,.89);
        g.fillStyle=c('#fff7d8'); g.fillRect(sx+.18,.98,.06,.89);
        g.fillRect(sx-.18,1.55,.81,.05);
        g.fillStyle=c('#e9b5a0'); g.fillRect(sx, .98, .18, .20);
        g.fillStyle=c('#e2b957'); g.fillRect(sx+.20, 1.0, .16, .18);
        g.fillStyle=c('#c57477'); g.fillRect(sx+.39, .98, .18, .20);
        g.fillStyle=c('#6a987a'); g.fillRect(sx, .88, .60, .09);
      }
    });
  };
  const shop = kit.boxFold({ w: 4.4, d: 2.5, wallH: 2.8, roofH: .95, overhang: .18,
    paper: stock, seed: 14, thickness: .06, edgeWidth: .045, print: { pxPerUnit: 96, effects: 1 },
    paints: {
      front: wallPrint,
      gable: (P) => { P.fill('#f4c9a1'); P.marks('stripe', { color:'#dca57e', alpha:.16, size:.1, angle:.12 }); },
      roof: (P) => { P.fill('#d57659'); P.marks('scallop', { color:'#9b4d3d', alpha:.37, size:.11, density:.8 }); },
    },
  });
  const shopH = hinge(shop, 0, .05, 0, 3);
  // Separate die-cut sign, door, and awning are mounted to the folding shop and follow its movement.
  const sign = rect(2.8, .56, '#f9e8ba', P => P.draw(g => ink(g, '花店营业', 0, .28, .38)), 22);
  if (!alpha) add(shop, sign, 0, 2.05, .16);
  const awning = rect(4.05, .58, '#ed9d7d', P => P.parts((g, c) => {
    g.fillStyle = c('#fff1dc'); for (let x = -1.92; x < 1.9; x += .6) g.fillRect(x, 0, .27, .58);
  }), 23);
  add(shop, awning, 0, 2.56, .26); awning.rotation.x = -.48;
  const entry = rect(1.06,1.81,'#49382f',P => P.parts((g,c) => {
    g.fillStyle=c('#a87253'); g.fillRect(-.42,.20,.84,.14);
    g.fillStyle=c('#7a9c81'); g.fillRect(-.36,.37,.15,.45);
    g.fillStyle=c('#e8aa7f'); g.fillRect(.06,.38,.18,.32);
  }), 25);
  add(shop,entry,0,.15,.135);
  const doorPivot = new THREE.Group(); doorPivot.position.set(-.53, .15, .19); shop.add(doorPivot);
  const door = rect(1.04, 1.79, '#b9d9c2', P => P.parts((g, c) => {
    g.fillStyle = c('#f7ebd4'); g.fillRect(-.41, .91, .82, .72);
    g.fillStyle = c('#84b8ab'); g.fillRect(-.34, .98, .68, .58);
    g.fillStyle = c('#fbe3ab'); g.fillRect(.24, .65, .1, .1);
    g.fillStyle = c('#88b2a1'); g.fillRect(-.37, .20, .74, .5);
  }), 26);
  add(doorPivot, door, .52, 0, 0);
  const tree = new THREE.Group();
  const trunk = rect(.24, 1.35, '#b17b59', null, 29); tree.add(trunk);
  const crown = kit.makeCard(shape.mound(paper.rng(22), { w: 1.48, h: 1.65, lobes: 6 }), {
    paper: stock, seed: 30, thickness:.05, edgeWidth:.04, pxPerUnit:86,
    paint: P => { P.fill('#8eb99a'); P.parts((g,c) => {
      for (let n=0;n<12;n++) { const x=-.55+(n%4)*.34, y=.38+Math.floor(n/4)*.34;
        g.fillStyle=c(n%2?'#cde0a9':'#f5d6b7'); g.beginPath(); g.ellipse(x,y,.1,.13,.35,0,Math.PI*2); g.fill(); }
    }); },
  });
  add(tree, crown, 0, .77, .05);
  const treeH = hinge(tree, -2.83, .05, .55, 1);
  const plant = rect(.9, .62, '#d88669', P => P.parts((g,c) => {
    g.fillStyle=c('#edb79b'); g.fillRect(-.36,.34,.72,.16);
  }), 33);
  const plantH=hinge(plant, 2.75, .05, .95, .7);
  // The foreground paper customer approaches the opening and raises a small order.
  const customer = new THREE.Group();
  const cut = (outline, color, seed, detail) => kit.makeCard(outline, {
    paper: stock, seed, thickness: .04, edgeWidth: .024, pxPerUnit: 144,
    paint: P => { P.fill(color); if (detail) P.parts(detail); },
  });
  for (const side of [-1, 1]) {
    add(customer, cut(shape.roundedRect(.16,.34), '#593c38', 70), side*.16, 0, .015);
    add(customer, cut(shape.roundedRect(.18,.4), '#b44535', 71), side*.34, .43, .035).rotation.z = side*.28;
  }
  add(customer, cut(shape.roundedRect(.67,.79,.26), '#ce5948', 72), 0, .2, .05);
  add(customer, cut(shape.roundedRect(.54,.47,.09), '#497a74', 73), 0, .24, .10);
  add(customer, cut(shape.ngon(28,.49), '#4e3430', 74), 0, 1.24, .06);
  add(customer, cut(shape.ngon(20,.19), '#4e3430', 75), .21, 1.68, .025);
  add(customer, cut(shape.ngon(32,.388), '#ffcfab', 76, (g,c) => {
    const dot = (x,y,rx,ry,tint) => {
      g.fillStyle=c(tint); g.beginPath(); g.ellipse(x,y,rx,ry,0,0,2*Math.PI); g.fill();
    };
    for (const side of [-1, 1]) {
      dot(side*.135, .032, .031, .052, '#382724');
      dot(side*.23, -.067, .062, .038, '#f88779');
    }
    g.strokeStyle=c('#532b23'); g.lineWidth=.024;
    g.beginPath(); g.moveTo(-.065,-.09); g.quadraticCurveTo(0,-.17,.065,-.09); g.stroke();
    dot(-.15,.28,.24,.135,'#4e3430'); dot(.20,.28,.19,.16,'#4e3430');
  }), 0, 1.18, .14);
  customer.rotation.y = .21;
  const customerH = hinge(customer, 2.22,.05,1.25,.8);
  const order = rect(.42,.32,'#fff2d4',P=>P.parts((g,c)=>{
    g.fillStyle=c('#cf775c');g.fillRect(-.15,.20,.30,.035);
    g.fillStyle=c('#a6c2a7');g.fillRect(-.15,.11,.20,.035);
  }),82);
  add(sceneRoot,order,1.92,.78,1.55);
  for (const x of [-.2,.2]) add(order, cut(shape.ngon(18,.085), '#ffd1ad', 83), x, .13, .05);
  if (!alpha) {
    // Distant layered silhouettes fill the tall frame around the pop-up.
    for (const [i, x, z, w, h, color] of [
      [0,-9,-11,13,4.3,'#90bdac'], [1,1,-10,12,4.7,'#86bdac'],
      [2,-6,-7,9,3,'#7ba993'], [3,1,-6,8,2.85,'#578c80']
    ]) {
      add(sceneRoot, cut(shape.mound(paper.rng(i+21), {w,h,lobes:4}), color, 90+i), x, -.1, z);
    }
    add(sceneRoot, cut(shape.ngon(48,.96), '#ffc155', 95), -3.5, 5.18, -10.6);
    for (const [i,x,y] of [[0,-8.4,4.72],[1,-6.5,5.32],[2,-1.5,4.88]]) {
      const cloud = shape.mound(paper.rng(22+i), {w:2.36,h:.78,lobes:3});
      add(sceneRoot, cut(cloud, '#fff9ed', 96+i), x, y, -10.8);
    }
    // Neighbouring folded façades form a small street behind the flower shop.
    for (const [i,x,z,name] of [[0,-3.75,-2.2,'书屋'],[1,3.75,-2.5,'面包']]) {
      const neighbor=kit.boxFold({w:1.9,d:1.35,wallH:1.95,roofH:.48,overhang:.10,paper:stock,
        seed:110+i,thickness:.05,edgeWidth:.035,print:{pxPerUnit:68,effects:1}, paints:{
          front:P=>{ P.fill(i?'#c4d9c0':'#f6d6bb');P.parts((g,c)=>{
            g.fillStyle=c('#f9e7ca');g.fillRect(-.7,.54,1.4,.85);
            g.fillStyle=c('#a7c8bc');g.fillRect(-.58,.65,1.16,.62);
          });},
          gable:P=>P.fill(i?'#a1baa2':'#d9ac97'), roof:P=>P.fill(i?'#8eac99':'#d29479'),
        }});
      const label=rect(1.25,.35,'#fff1db',P=>P.draw(g=>ink(g,name,0,.17,.22)),112+i);
      add(neighbor,label,0,1.45,.12);add(sceneRoot,neighbor,x,.05,z);
    }
    for (const [i,x,z] of [[0,-3.65,-2.0],[1,3.65,-2.4],[2,-4.5,-3.4],[3,4.5,-3.7]]) {
      const bush = kit.makeCard(shape.mound(paper.rng(105+i), {w:1.4,h:.9,lobes:6}), {
        paper:stock,seed:90+i,thickness:.05,edgeWidth:.035,pxPerUnit:74,
        paint:P=>{P.fill(i%2?'#aec59a':'#88b19a');P.marks('leaf',{color:'#e6d5a9',alpha:.56,size:.11,density:.8});}
      });
      add(sceneRoot,bush,x,.05,z);
    }
  }
  // In the short upper overlay lane the words need their own wide hinged sign.
  let flagH, introH;
  if (alpha) {
    const ticket = (label, color, seed) => kit.makeCard(shape.roundedRect(11.54,3.42,.46), {
      paper:stock, seed, thickness:.09, edgeWidth:.05, pxPerUnit:112,
      paint:P => {
        P.fill(color);
        P.draw(g => ink(g, label, 0, 1.68, 2.34, '#173d41'));
        P.parts((g,c) => {
          g.fillStyle=c('#cd5940');
          for (const x of [-5.28,5.28]) {
            g.beginPath(); g.arc(x,1.72,.16,0,Math.PI*2); g.fill();
          }
        });
      }
    });
    introH = hinge(ticket('开家小店','#fff6de',41),9.46,.14,-.20,2);
    flagH = hinge(ticket('开始接单','#ffc756',42),9.46,.14,.14,2);
  } else {
    const flag = rect(2.12, .86, '#ffcc57', P=>P.draw(g=>ink(g, '接单啦', 0, .43, .53)), 35);
    flagH = kit.hinge(flag,{at:new THREE.Vector3(.82,3.4,.34),open:0,size:.5});
    shop.add(flagH.group);
  }
  const anchor = (brief.word_anchors || []).find(w => String(w.text).includes('接单'));
  const flagAt = anchor ? anchor.start : seconds*.5;
  // Two chunky layered flower bouquets flank the entrance and rise with their own paper hinges.
  const bouquets = [];
  for (const [i,x] of [-1.83,1.83].entries()) {
    const bouquet = new THREE.Group();
    const leaves = kit.makeCard(shape.mound(paper.rng(38+i),{w:.80,h:.68,lobes:5}),{
      paper:stock,seed:40+i,thickness:.04,edgeWidth:.035,pxPerUnit:86,
      paint:P=>{P.fill('#77a88a');P.parts((g,c)=>{
        for(let n=0;n<7;n++){const x=-.27+(n%3)*.25,y=.21+Math.floor(n/3)*.17;
          g.fillStyle=c(['#f5d67c','#f4a4a5','#f6dfc7'][n%3]);g.beginPath();g.arc(x,y,.11,0,Math.PI*2);g.fill();}
      });}
    });
    add(bouquet,leaves,0,.40,.05);
    const pot=rect(.70,.48,'#d8876d',P=>P.parts((g,c)=>{g.fillStyle=c('#f6c2a2');g.fillRect(-.30,.32,.60,.10);}),44+i);
    add(bouquet,pot,0,0,.12); bouquets.push(hinge(bouquet,x,.05,.50,.7));
  }
  // Purely time-indexed spring for deterministic capture at arbitrary frames.
  const rise = (t, delay, duration) => {
    const u = Math.max(0, Math.min(1, (t-delay)/duration));
    return 1 - Math.exp(-6*u) * (Math.cos(8*u) + .75*Math.sin(8*u));
  };
  const ease = u => { u=Math.max(0,Math.min(1,u)); return u*u*(3-2*u); };
  return time => {
    const t = Math.max(0, Math.min(seconds, time));
    clock=t; configureCamera();
    const p = Math.max(0, Math.min(1.08, rise(t,.08,Math.max(.55,seconds*.36))));
    // Kit's own hinge and fold linkage are used, with the scripted spring evaluated from the absolute clock.
    shopH.pivot.rotation.x = (-Math.PI/2+.01)*(1-p); shop.userData.follow(Math.max(0,Math.min(1,p)));
    const tp = Math.max(0, Math.min(1.08, rise(t,.42,Math.max(.45,seconds*.25))));
    treeH.pivot.rotation.x=(-Math.PI/2+.01)*(1-tp);
    const pp = Math.max(0, Math.min(1.08, rise(t,.52,Math.max(.4,seconds*.22))));
    plantH.pivot.rotation.x=(-Math.PI/2+.01)*(1-pp);
    doorPivot.rotation.y = -.48*ease((t-seconds*.48)/(seconds*.23));
    const bp = Math.max(0, Math.min(1.08, rise(t,.5,Math.max(.4,seconds*.24))));
    for (const b of bouquets) b.pivot.rotation.x = (-Math.PI/2+.01)*(1-bp);
    const cp=Math.max(0,Math.min(1.05,rise(t,.65,Math.max(.45,seconds*.2))));
    customerH.pivot.rotation.x=(-Math.PI/2+.01)*(1-cp);
    const walk=ease((t-seconds*.35)/(seconds*.27));
    customerH.group.position.x=2.22-.45*walk;
    const offer=ease((t-flagAt)/(seconds*.25));
    order.position.set(customerH.group.position.x-.97*offer,.61+.18*Math.sin(offer*Math.PI),1.55-.5*offer);
    order.visible = t>=seconds*.35;
    if (introH) {
      const start = rise(t,.14,.63);
      const close = ease((t-flagAt+.28)/.28);
      introH.pivot.rotation.x = -Math.PI/2*(1-start*(1-close));
      introH.group.visible = t < flagAt;
      flagH.group.visible = t >= flagAt;
    }
    const fp=Math.max(0,Math.min(1.08,rise(t,flagAt,Math.max(.35,seconds*.18))));
    flagH.pivot.rotation.x=(-Math.PI/2+.01)*(1-fp);
  };
}
