(function () {
  const dateSelect = document.getElementById("date-select");
  const btnTheme = document.getElementById("btn-theme");
  const metaDate = document.getElementById("meta-date");
  const metaEngine = document.getElementById("meta-engine");
  const content = document.getElementById("content");

  // Theme initialization (respects saved preference or system dark mode)
  function initTheme() {
    const saved = localStorage.getItem("briefing_theme");
    const prefersDark = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
    const theme = saved || (prefersDark ? "dark" : "light");
    document.documentElement.setAttribute("data-theme", theme);
  }
  initTheme();

  btnTheme.addEventListener("click", () => {
    const cur = document.documentElement.getAttribute("data-theme") === "dark" ? "dark" : "light";
    const next = cur === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    try { localStorage.setItem("briefing_theme", next); } catch {}
  });

  function esc(str) {
    const div = document.createElement("div");
    div.textContent = str == null ? "" : String(str);
    return div.innerHTML;
  }

  function renderEdition(ed) {
    if (!ed) {
      content.innerHTML = `<div class="empty-state">暂无该日期的早报记录。</div>`;
      return;
    }

    metaDate.textContent = `${ed.date} · 更新于 ${ed.generated_at || ""}`;
    metaEngine.textContent = ed.engine && ed.engine.startsWith("gemini")
      ? `由 ${ed.engine} 智能精炼`
      : "GitHub Actions 云端自动编排";

    let html = "";

    if (ed.lead_summary) {
      html += `
        <section class="lead-box">
          <div class="lead-label">今日风向速览</div>
          <p class="lead-text">${esc(ed.lead_summary)}</p>
        </section>
      `;
    }

    // Section 1: AI & Tech News
    const news = Array.isArray(ed.ai_news) ? ed.ai_news : [];
    html += `
      <div class="sec-head">
        <h2 class="sec-title">一、AI 与科技圈热点</h2>
        <span class="sec-count">精选 ${news.length} 条</span>
      </div>
      <div class="card-list">
    `;
    news.forEach((n, idx) => {
      html += `
        <a class="news-card" href="${esc(n.url || "#")}" target="_blank" rel="noopener noreferrer">
          <div class="card-tags">
            <span class="tag-pill">${esc(n.tag || "科技前沿")}</span>
            <span class="source-txt">${esc(n.source || "原文链接")} ↗</span>
          </div>
          <h3 class="card-title">${idx + 1}. ${esc(n.title)}</h3>
          <p class="card-desc">${esc(n.summary)}</p>
        </a>
      `;
    });
    html += `</div>`;

    // Section 2: GitHub Rising Open-Source Repos
    const repos = Array.isArray(ed.github_repos) ? ed.github_repos : [];
    html += `
      <div class="sec-head">
        <h2 class="sec-title">二、GitHub 热门飙升开源项目</h2>
        <span class="sec-count">精选 ${repos.length} 个</span>
      </div>
      <div class="card-list">
    `;
    repos.forEach((r) => {
      const stars = Number(r.stars || 0).toLocaleString();
      html += `
        <a class="news-card" href="${esc(r.url || "#")}" target="_blank" rel="noopener noreferrer">
          <div class="repo-head">
            <span class="repo-name">${esc(r.full_name)}</span>
            <div class="repo-badges">
              <span>${esc(r.language || "Open Source")}</span>
              <span class="star-badge">★ ${esc(stars)}</span>
            </div>
          </div>
          <div class="repo-subtitle">${esc(r.title_cn || "")}</div>
          <p class="card-desc">${esc(r.highlights || "")}</p>
        </a>
      `;
    });
    html += `</div>`;

    // Section 3: Pick of the Day
    if (ed.pick_of_the_day && ed.pick_of_the_day.title) {
      const p = ed.pick_of_the_day;
      html += `
        <a class="pick-box" href="${esc(p.url || "#")}" target="_blank" rel="noopener noreferrer">
          <div class="pick-kicker">TODAY'S PICK · 今日必看推荐</div>
          <h3 class="pick-title">${esc(p.title)} ↗</h3>
          <p class="pick-reason">${esc(p.reason || "")}</p>
        </a>
      `;
    }

    content.innerHTML = html;
  }

  async function loadDate(dateStr) {
    try {
      const resp = await fetch(`./data/${encodeURIComponent(dateStr)}.json?t=${Date.now()}`);
      if (!resp.ok) throw new Error("HTTP " + resp.status);
      const ed = await resp.json();
      renderEdition(ed);
    } catch (err) {
      content.innerHTML = `<div class="empty-state">读取 ${esc(dateStr)} 早报失败：${esc(err.message)}</div>`;
    }
  }

  async function boot() {
    try {
      const resp = await fetch(`./data/index.json?t=${Date.now()}`);
      if (!resp.ok) throw new Error("首期早报正在云端生成中，请稍候几十秒刷新页面！");
      const manifest = await resp.json();
      const dates = Array.isArray(manifest.dates) ? manifest.dates : [];

      dateSelect.innerHTML = "";
      dates.forEach((d) => {
        const opt = document.createElement("option");
        opt.value = d;
        opt.textContent = d;
        dateSelect.appendChild(opt);
      });

      dateSelect.addEventListener("change", () => {
        loadDate(dateSelect.value);
      });

      if (manifest.latest) {
        renderEdition(manifest.latest);
      } else if (dates.length > 0) {
        loadDate(dates[0]);
      }
    } catch (err) {
      content.innerHTML = `<div class="empty-state">${esc(err.message)}</div>`;
    }
  }

  boot();
})();
