// Rendu des traits, partagé TV / téléphone. Coordonnées en unités du tableau (1600 × 900).
const LARGEUR = 1600, HAUTEUR = 900;
let FOND = "#fff3c4";   // autour de la feuille, quand elle ne remplit pas le canvas

// Peint un segment (ou un point) d'un trait, de l'indice i-1 à i, avec la vue v = {k, ox, oy}.
function segment(ctx, trait, i, v) {
  const p = trait.p, a = p[Math.max(0, i - 1)], b = p[i];
  ctx.strokeStyle = trait.c;
  ctx.lineWidth = Math.max(trait.w * v.k, 0.5);
  ctx.lineCap = ctx.lineJoin = "round";
  ctx.beginPath();
  ctx.moveTo(v.ox + a[0] * v.k, v.oy + a[1] * v.k);
  ctx.lineTo(v.ox + b[0] * v.k + (a === b ? 0.01 : 0), v.oy + b[1] * v.k);
  ctx.stroke();
}

function peindreTout(ctx, traits, v) {
  const c = ctx.canvas;
  ctx.fillStyle = FOND;
  ctx.fillRect(0, 0, c.width, c.height);
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(v.ox, v.oy, LARGEUR * v.k, HAUTEUR * v.k);
  ctx.save();
  ctx.beginPath();
  ctx.rect(v.ox, v.oy, LARGEUR * v.k, HAUTEUR * v.k);
  ctx.clip();
  for (const t of traits) {
    ctx.strokeStyle = t.c;
    ctx.lineWidth = Math.max(t.w * v.k, 0.5);
    ctx.lineCap = ctx.lineJoin = "round";
    ctx.beginPath();
    t.p.forEach(([x, y], i) => {
      const sx = v.ox + x * v.k, sy = v.oy + y * v.k;
      i ? ctx.lineTo(sx, sy) : ctx.moveTo(sx, sy);
    });
    if (t.p.length === 1) ctx.lineTo(v.ox + t.p[0][0] * v.k + 0.01, v.oy + t.p[0][1] * v.k);
    ctx.stroke();
  }
  ctx.restore();
}

// Canvas net sur écran haute densité : taille interne = taille affichée × devicePixelRatio.
function ajusterCanvas(canvas) {
  const d = window.devicePixelRatio || 1;   // client* : sans la bordure éventuelle du canvas
  canvas.width = Math.round(canvas.clientWidth * d);
  canvas.height = Math.round(canvas.clientHeight * d);
  return d;
}

function esc(t) {
  return String(t).replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
}
