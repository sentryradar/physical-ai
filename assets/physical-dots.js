(function () {
  const canvas = document.getElementById("hero-ai-dots") || document.getElementById("hero-globe");
  if (!canvas || !canvas.getContext) return;
  const ctx = canvas.getContext("2d");

  const SAMPLE_W = 400;
  const SAMPLE_H = 260;
  const offCanvas = document.createElement("canvas");
  offCanvas.width = SAMPLE_W;
  offCanvas.height = SAMPLE_H;
  const offCtx = offCanvas.getContext("2d", { willReadFrequently: true });

  const POOL_SIZE = 3400;

  function seededShuffle(arr) {
    let seed = 421337;
    for (let i = arr.length - 1; i > 0; i--) {
      seed = (seed * 1664525 + 1013904223) >>> 0;
      const j = seed % (i + 1);
      const tmp = arr[i];
      arr[i] = arr[j];
      arr[j] = tmp;
    }
    return arr;
  }

  function lerp(a, b, t) {
    return a + (b - a) * t;
  }

  const PALETTES = {
    "전체": {
      dark: [[56, 189, 248], [52, 211, 153]],
      light: [[2, 132, 199], [5, 150, 105]]
    },
    "휴머노이드": {
      dark: [[251, 146, 60], [251, 191, 36]],
      light: [[194, 65, 12], [180, 83, 9]]
    },
    "자율주행": {
      dark: [[96, 165, 250], [34, 211, 238]],
      light: [[29, 78, 216], [2, 132, 199]]
    },
    "산업로보틱스": {
      dark: [[148, 163, 184], [56, 189, 248]],
      light: [[51, 65, 85], [3, 105, 161]]
    },
    "월드모델": {
      dark: [[192, 132, 252], [129, 140, 248]],
      light: [[126, 34, 206], [67, 56, 202]]
    },
    "무인이동체": {
      dark: [[45, 212, 191], [74, 222, 128]],
      light: [[15, 118, 110], [21, 128, 61]]
    }
  };

  function renderShape(name) {
    const w = SAMPLE_W;
    const h = SAMPLE_H;
    const cx = w * 0.5;
    const cy = h * 0.5;
    offCtx.clearRect(0, 0, w, h);
    offCtx.globalCompositeOperation = "source-over";
    offCtx.fillStyle = "#ffffff";
    offCtx.strokeStyle = "#ffffff";
    offCtx.lineCap = "round";
    offCtx.lineJoin = "round";

    if (name === "휴머노이드") {
      // Humanoid head + visor + torso + arms + legs
      offCtx.beginPath();
      offCtx.arc(cx, cy - 68, 24, 0, Math.PI * 2);
      offCtx.fill();
      offCtx.globalCompositeOperation = "destination-out";
      offCtx.fillRect(cx - 14, cy - 73, 28, 7);
      offCtx.globalCompositeOperation = "source-over";
      // Torso
      offCtx.lineWidth = 10;
      offCtx.beginPath();
      offCtx.moveTo(cx - 34, cy - 34);
      offCtx.lineTo(cx + 34, cy - 34);
      offCtx.lineTo(cx + 24, cy + 28);
      offCtx.lineTo(cx - 24, cy + 28);
      offCtx.closePath();
      offCtx.fill();
      // Arms
      offCtx.lineWidth = 14;
      offCtx.beginPath();
      offCtx.moveTo(cx - 38, cy - 26);
      offCtx.lineTo(cx - 58, cy + 20);
      offCtx.lineTo(cx - 50, cy + 44);
      offCtx.moveTo(cx + 38, cy - 26);
      offCtx.lineTo(cx + 58, cy + 20);
      offCtx.lineTo(cx + 50, cy + 44);
      offCtx.stroke();
      // Legs
      offCtx.lineWidth = 16;
      offCtx.beginPath();
      offCtx.moveTo(cx - 16, cy + 32);
      offCtx.lineTo(cx - 22, cy + 86);
      offCtx.moveTo(cx + 16, cy + 32);
      offCtx.lineTo(cx + 22, cy + 86);
      offCtx.stroke();
      return;
    }

    if (name === "자율주행") {
      // Autonomous car silhouette + roof LiDAR + sensor arcs
      offCtx.lineWidth = 9;
      offCtx.beginPath();
      offCtx.moveTo(cx - 98, cy + 28);
      offCtx.lineTo(cx - 88, cy - 6);
      offCtx.lineTo(cx - 50, cy - 42);
      offCtx.lineTo(cx + 42, cy - 42);
      offCtx.lineTo(cx + 76, cy - 6);
      offCtx.lineTo(cx + 102, cy + 6);
      offCtx.lineTo(cx + 102, cy + 28);
      offCtx.closePath();
      offCtx.stroke();
      // Wheels
      offCtx.beginPath();
      offCtx.arc(cx - 54, cy + 34, 21, 0, Math.PI * 2);
      offCtx.arc(cx + 56, cy + 34, 21, 0, Math.PI * 2);
      offCtx.fill();
      offCtx.globalCompositeOperation = "destination-out";
      offCtx.beginPath();
      offCtx.arc(cx - 54, cy + 34, 9, 0, Math.PI * 2);
      offCtx.arc(cx + 56, cy + 34, 9, 0, Math.PI * 2);
      offCtx.fill();
      offCtx.globalCompositeOperation = "source-over";
      // Roof LiDAR dome + waves
      offCtx.fillRect(cx - 16, cy - 58, 32, 16);
      offCtx.lineWidth = 6;
      for (const r of [34, 54]) {
        offCtx.beginPath();
        offCtx.arc(cx, cy - 54, r, -Math.PI * 0.78, -Math.PI * 0.22);
        offCtx.stroke();
      }
      return;
    }

    if (name === "산업로보틱스") {
      // Articulated industrial robot arm + base + claw
      offCtx.fillRect(cx - 66, cy + 60, 86, 22);
      offCtx.lineWidth = 20;
      offCtx.beginPath();
      offCtx.moveTo(cx - 24, cy + 56);
      offCtx.lineTo(cx - 64, cy - 8);
      offCtx.lineTo(cx + 8, cy - 64);
      offCtx.lineTo(cx + 68, cy - 22);
      offCtx.stroke();
      // Joint rings
      for (const [jx, jy] of [[cx - 24, cy + 56], [cx - 64, cy - 8], [cx + 8, cy - 64]]) {
        offCtx.beginPath();
        offCtx.arc(jx, jy, 17, 0, Math.PI * 2);
        offCtx.fill();
        offCtx.globalCompositeOperation = "destination-out";
        offCtx.beginPath();
        offCtx.arc(jx, jy, 7, 0, Math.PI * 2);
        offCtx.fill();
        offCtx.globalCompositeOperation = "source-over";
      }
      // Gripper
      offCtx.lineWidth = 9;
      offCtx.beginPath();
      offCtx.moveTo(cx + 68, cy - 22);
      offCtx.lineTo(cx + 96, cy - 38);
      offCtx.moveTo(cx + 68, cy - 22);
      offCtx.lineTo(cx + 96, cy + 2);
      offCtx.stroke();
      return;
    }

    if (name === "월드모델") {
      // 3D isometric wireframe cube + internal neural lattice nodes
      const r = 84;
      const pts = [];
      for (let i = 0; i < 6; i++) {
        const a = (Math.PI / 3) * i - Math.PI / 2;
        pts.push([cx + Math.cos(a) * r, cy + Math.sin(a) * r]);
      }
      offCtx.lineWidth = 9;
      offCtx.beginPath();
      offCtx.moveTo(pts[0][0], pts[0][1]);
      for (let i = 1; i < 6; i++) offCtx.lineTo(pts[i][0], pts[i][1]);
      offCtx.closePath();
      offCtx.stroke();
      // Inner axes
      offCtx.lineWidth = 7;
      for (const idx of [0, 2, 4]) {
        offCtx.beginPath();
        offCtx.moveTo(cx, cy);
        offCtx.lineTo(pts[idx][0], pts[idx][1]);
        offCtx.stroke();
      }
      offCtx.lineWidth = 4;
      for (const idx of [1, 3, 5]) {
        offCtx.beginPath();
        offCtx.moveTo(cx, cy);
        offCtx.lineTo(pts[idx][0], pts[idx][1]);
        offCtx.stroke();
      }
      for (const [px, py] of [[cx, cy], ...pts]) {
        offCtx.beginPath();
        offCtx.arc(px, py, 10, 0, Math.PI * 2);
        offCtx.fill();
      }
      return;
    }

    if (name === "무인이동체") {
      // Quadcopter drone silhouette
      offCtx.lineWidth = 11;
      offCtx.beginPath();
      offCtx.moveTo(cx - 78, cy - 46);
      offCtx.lineTo(cx + 78, cy + 46);
      offCtx.moveTo(cx + 78, cy - 46);
      offCtx.lineTo(cx - 78, cy + 46);
      offCtx.stroke();
      // Body
      offCtx.beginPath();
      offCtx.arc(cx, cy, 24, 0, Math.PI * 2);
      offCtx.fill();
      offCtx.globalCompositeOperation = "destination-out";
      offCtx.beginPath();
      offCtx.arc(cx, cy, 10, 0, Math.PI * 2);
      offCtx.fill();
      offCtx.globalCompositeOperation = "source-over";
      // Four rotor rings
      offCtx.lineWidth = 7;
      for (const [rx, ry] of [[cx - 78, cy - 46], [cx + 78, cy - 46], [cx - 78, cy + 46], [cx + 78, cy + 46]]) {
        offCtx.beginPath();
        offCtx.arc(rx, ry, 28, 0, Math.PI * 2);
        offCtx.stroke();
        offCtx.beginPath();
        offCtx.arc(rx, ry, 7, 0, Math.PI * 2);
        offCtx.fill();
      }
      return;
    }

    // Default ("전체"): precision robotic gear & sensor core
    const outerR = 78;
    const innerR = 56;
    const teeth = 8;
    offCtx.beginPath();
    for (let i = 0; i < teeth * 2; i++) {
      const a = (i * Math.PI) / teeth;
      const rad = i % 2 === 0 ? outerR : innerR;
      const px = cx + Math.cos(a) * rad;
      const py = cy + Math.sin(a) * rad;
      if (i === 0) offCtx.moveTo(px, py);
      else offCtx.lineTo(px, py);
    }
    offCtx.closePath();
    offCtx.fill();
    offCtx.globalCompositeOperation = "destination-out";
    offCtx.beginPath();
    offCtx.arc(cx, cy, 34, 0, Math.PI * 2);
    offCtx.fill();
    offCtx.globalCompositeOperation = "source-over";
    offCtx.beginPath();
    offCtx.arc(cx, cy, 16, 0, Math.PI * 2);
    offCtx.fill();
  }

  function sampleOffscreenPixels(minAlpha) {
    const data = offCtx.getImageData(0, 0, SAMPLE_W, SAMPLE_H).data;
    const pts = [];
    const step = 2;
    for (let y = 0; y < SAMPLE_H; y += step) {
      for (let x = 0; x < SAMPLE_W; x += step) {
        const a = data[(y * SAMPLE_W + x) * 4 + 3];
        if (a > minAlpha) {
          pts.push({
            nx: (x - SAMPLE_W * 0.5) / (SAMPLE_W * 0.5),
            ny: (y - SAMPLE_H * 0.5) / (SAMPLE_H * 0.5)
          });
        }
      }
    }
    if (!pts.length) return [{ nx: 0, ny: 0 }];
    seededShuffle(pts);
    return pts;
  }

  const targetCache = {};
  let currentLab = "전체";

  function getTargets(name) {
    if (!targetCache[name]) {
      renderShape(name);
      targetCache[name] = sampleOffscreenPixels(80);
    }
    return targetCache[name];
  }

  const particles = [];
  for (let i = 0; i < POOL_SIZE; i++) {
    particles.push({
      nx: (Math.random() - 0.5) * 1.4,
      ny: (Math.random() - 0.5) * 1.2,
      tnx: 0,
      tny: 0,
      r: 56,
      g: 189,
      b: 248,
      tr: 56,
      tg: 189,
      tb: 248,
      seed: i * 0.31,
      size: 1.35 + (i % 3) * 0.16
    });
  }

  function applyTargets(labName, instant) {
    currentLab = PALETTES[labName] ? labName : "전체";
    const targets = getTargets(currentLab);
    const isDark = document.documentElement.getAttribute("data-theme") === "dark";
    const pair = PALETTES[currentLab][isDark ? "dark" : "light"];
    const c1 = pair[0];
    const c2 = pair[1];

    for (let i = 0; i < POOL_SIZE; i++) {
      const p = particles[i];
      const tgt = targets[i % targets.length];
      p.tnx = tgt.nx;
      p.tny = tgt.ny;
      const mix = Math.min(1, Math.max(0, (tgt.nx + 1) * 0.5));
      p.tr = lerp(c1[0], c2[0], mix);
      p.tg = lerp(c1[1], c2[1], mix);
      p.tb = lerp(c1[2], c2[2], mix);
      if (instant) {
        p.nx = p.tnx;
        p.ny = p.tny;
        p.r = p.tr;
        p.g = p.tg;
        p.b = p.tb;
      }
    }
  }

  let width = 0;
  let height = 0;
  let dpr = 1;
  let phase = 0;
  const reducedMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  function resize() {
    const rect = canvas.getBoundingClientRect();
    width = Math.max(1, rect.width);
    height = Math.max(1, rect.height);
    dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(width * dpr);
    canvas.height = Math.round(height * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }

  function drawFrame() {
    ctx.clearRect(0, 0, width, height);
    const isDark = document.documentElement.getAttribute("data-theme") === "dark";

    const stageRect = canvas.getBoundingClientRect();
    const textEl = document.querySelector(".hero-text-col--briefing");
    const textRect = textEl ? textEl.getBoundingClientRect() : null;
    const isStacked = width < 960;
    let spanX, spanY, cx, cy;
    if (isStacked) {
      const gap = 18;
      const textBottom = textRect ? (textRect.bottom - stageRect.top) + gap : height * 0.42;
      const availH = Math.max(140, height - textBottom - gap);
      spanX = Math.min(width * 0.36, availH * 0.66, 134);
      spanY = spanX * (SAMPLE_H / SAMPLE_W);
      cx = width * 0.50;
      cy = textBottom + availH * 0.50;
    } else {
      const textRight = textRect ? (textRect.right - stageRect.left) + 28 : width * 0.58;
      const availW = Math.max(220, width - textRight - 16);
      spanX = Math.min(availW * 0.46, height * 0.62, 178);
      spanY = spanX * (SAMPLE_H / SAMPLE_W);
      cx = Math.max(textRight + spanX, width * 0.76);
      cy = Math.max(spanY + 20, height * 0.53);
    }

    const pair = PALETTES[currentLab][isDark ? "dark" : "light"];
    const c1 = pair[0];
    const maxSafeGlow = Math.max(24, Math.min(cx, width - cx, cy, height - cy) * 0.92);
    const glowR = Math.min(spanX * 1.05, maxSafeGlow);
    const glow = ctx.createRadialGradient(cx, cy, glowR * 0.08, cx, cy, glowR);
    glow.addColorStop(0, "rgba(" + c1[0] + "," + c1[1] + "," + c1[2] + "," + (isDark ? "0.14" : "0.15") + ")");
    glow.addColorStop(0.55, "rgba(" + c1[0] + "," + c1[1] + "," + c1[2] + "," + (isDark ? "0.045" : "0.05") + ")");
    glow.addColorStop(1, "rgba(" + c1[0] + "," + c1[1] + "," + c1[2] + ",0)");
    ctx.fillStyle = glow;
    ctx.beginPath();
    ctx.arc(cx, cy, glowR, 0, Math.PI * 2);
    ctx.fill();

    const baseAlpha = isDark ? 0.88 : 0.93;
    for (let i = 0; i < POOL_SIZE; i++) {
      const p = particles[i];
      const wobbleX = reducedMotion ? 0 : Math.sin(phase * 1.4 + p.seed) * 0.38;
      const wobbleY = reducedMotion ? 0 : Math.cos(phase * 1.2 + p.seed * 1.3) * 0.38;
      const sx = cx + p.nx * spanX + wobbleX;
      const sy = cy + p.ny * spanY + wobbleY;
      const shimmer = 0.88 + 0.12 * Math.sin(phase * 2 + p.seed);
      ctx.fillStyle =
        "rgba(" +
        Math.round(p.r) + "," +
        Math.round(p.g) + "," +
        Math.round(p.b) + "," +
        (baseAlpha * shimmer).toFixed(3) +
        ")";
      ctx.beginPath();
      ctx.arc(sx, sy, p.size, 0, Math.PI * 2);
      ctx.fill();
    }
  }

  function tick() {
    phase += 0.03;
    for (let i = 0; i < POOL_SIZE; i++) {
      const p = particles[i];
      p.nx += (p.tnx - p.nx) * 0.13;
      p.ny += (p.tny - p.ny) * 0.13;
      p.r += (p.tr - p.r) * 0.09;
      p.g += (p.tg - p.g) * 0.09;
      p.b += (p.tb - p.b) * 0.09;
    }
    drawFrame();
    window.requestAnimationFrame(tick);
  }

  window.SentryRadarAiDots = {
    focusLab: function (labName) {
      applyTargets(labName || "전체", reducedMotion);
      drawFrame();
    }
  };

  resize();
  applyTargets("전체", true);
  drawFrame();

  if (!reducedMotion) {
    window.requestAnimationFrame(tick);
  }

  if (typeof ResizeObserver !== "undefined") {
    const ro = new ResizeObserver(function () {
      resize();
      drawFrame();
    });
    ro.observe(canvas);
  } else {
    window.addEventListener("resize", function () {
      resize();
      drawFrame();
    });
  }

  if (typeof MutationObserver !== "undefined") {
    const mo = new MutationObserver(function () {
      applyTargets(currentLab, true);
      drawFrame();
    });
    mo.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  }
})();
