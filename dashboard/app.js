(() => {
  const data = window.IG_DASHBOARD;
  if (!data) return;

  const esc = (s) =>
    String(s ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");

  const getActiveBrand = () => {
    const params = new URLSearchParams(window.location.search);
    const q = params.get("brand");
    if (q && data.brands[q]) {
      localStorage.setItem("ig_agent_brand", q);
      return q;
    }
    const saved = localStorage.getItem("ig_agent_brand");
    if (saved && data.brands[saved]) return saved;
    return data.default_brand || data.brand_order[0];
  };

  let activeBrand = getActiveBrand();

  const wireCopyButtons = (root = document) => {
    root.querySelectorAll("button[data-copy]").forEach((btn) => {
      if (btn.dataset.wired) return;
      btn.dataset.wired = "1";
      btn.addEventListener("click", async () => {
        const txt = btn.getAttribute("data-copy") || "";
        const orig = btn.textContent;
        try {
          await navigator.clipboard.writeText(txt);
          btn.textContent = "Copied!";
        } catch {
          btn.textContent = "Copy failed";
        }
        setTimeout(() => (btn.textContent = orig), 1400);
      });
    });
  };

  const renderHeader = () => {
    const b = data.brands[activeBrand];
    if (!b) return;
    const titleEl = document.getElementById("desk-title");
    const subEl = document.getElementById("desk-sub");
    const stampEl = document.getElementById("stamp");
    const swEl = document.getElementById("brand-switch");

    if (titleEl) titleEl.textContent = `${b.handle} · IG Agency`;
    if (subEl) {
      const stateTag = b.enabled ? b.active_phase : "standby (awaiting ID/token)";
      subEl.textContent = `${b.tagline} — ${stateTag}`;
    }
    if (stampEl) stampEl.textContent = `Built ${data.generated_at}`;

    if (swEl) {
      swEl.innerHTML = data.brand_order
        .map((key) => {
          const item = data.brands[key];
          const pressed = key === activeBrand ? "true" : "false";
          const suffix = item.enabled ? "" : " (standby)";
          return `<button type="button" data-brand="${esc(key)}" aria-pressed="${pressed}">${esc(item.handle)}${suffix}</button>`;
        })
        .join("");
      swEl.querySelectorAll("button[data-brand]").forEach((btn) => {
        btn.addEventListener("click", () => {
          activeBrand = btn.getAttribute("data-brand");
          localStorage.setItem("ig_agent_brand", activeBrand);
          renderAll();
        });
      });
    }
  };

  const renderOverview = () => {
    const b = data.brands[activeBrand];
    if (!b) return;

    const healthEl = document.getElementById("health-grid");
    if (healthEl) {
      const h = data.health || {};
      const meta = (h.meta && h.meta[activeBrand]) || { status: b.enabled ? "idle" : "standby", reason: "Run setup_check.py" };
      const drive = (h.gdrive && h.gdrive[activeBrand]) || { status: "skipped", reason: "Not configured yet" };
      const cards = [
        {
          name: `Meta ${b.handle}`,
          status: meta.status || "idle",
          msg: meta.username ? `@${meta.username} · ${meta.graph_version || "v27.0"}` : meta.reason || "Check pending",
        },
        {
          name: "Cloudflare R2",
          status: (h.r2 && h.r2.status) || "idle",
          msg: (h.r2 && (h.r2.bucket || h.r2.reason)) || "your-r2-bucket",
        },
        {
          name: "Telegram Bot",
          status: (h.telegram && h.telegram.status) || "idle",
          msg: (h.telegram && (h.telegram.bot_username || h.telegram.reason)) || "Chat locked",
        },
        {
          name: "Gemini Flash",
          status: (h.gemini && h.gemini.status) || "idle",
          msg: (h.gemini && (h.gemini.model || h.gemini.reason)) || "Model unset",
        },
        {
          name: "Google Drive",
          status: drive.status || "skipped",
          msg: drive.inbox_name ? `Inbox: ${drive.inbox_name}` : drive.reason || "Skipped until configured",
        },
        {
          name: "FFmpeg",
          status: (h.ffmpeg && h.ffmpeg.status) || "warn",
          msg: (h.ffmpeg && h.ffmpeg.path) || "Check PATH",
        },
      ];
      healthEl.innerHTML = cards
        .map(
          (c) => `<div class="health-card"><div class="hk"><span>${esc(c.name)}</span><span class="pill s-${esc(c.status)}">${esc(c.status)}</span></div><div class="hm">${esc(c.msg)}</div></div>`
        )
        .join("");
    }

    const funnelEl = document.getElementById("funnel");
    if (funnelEl) {
      const stages = [
        ["prepped", "Prepped"],
        ["drafted", "Drafted"],
        ["approved", "Approved"],
        ["published", "Published"],
        ["rejected", "Rejected"],
      ];
      funnelEl.innerHTML =
        stages
          .map(([k, lbl]) => {
            const v = b.funnel[k] || 0;
            return `<div class="${v === 0 ? "zero" : ""}"><b>${v}</b><span>${lbl}</span></div>`;
          })
          .join("") +
        `<div class="${b.pending_comments === 0 ? "zero" : ""}"><b>${b.pending_comments}</b><span>Comments Queue</span></div>`;
    }

    const deckEl = document.getElementById("deck");
    if (deckEl) {
      const items = data.next_actions || [];
      if (!items.length) {
        deckEl.innerHTML = `<li class="empty">No items on deck.</li>`;
      } else {
        deckEl.innerHTML = items
          .map(
            (it) => `<li class="${it.status === "today" ? "today" : ""}">
              <div class="when"><b>${esc(it.when)}</b></div>
              <div class="what">
                <div class="title">${esc(it.title)}</div>
                <div class="detail">${esc(it.detail)}</div>
                ${it.ref ? `<div class="ref">${esc(it.ref)}</div>` : ""}
              </div>
              <span class="kind k-${esc(it.kind)}">${esc(it.kind)}</span>
            </li>`
          )
          .join("");
      }
    }

    const topEl = document.getElementById("top-posts");
    if (topEl) {
      const published = b.posts
        .filter((p) => p.status === "published")
        .sort((x, y) => y.saves + y.shares - (x.saves + x.shares))
        .slice(0, 5);
      if (!published.length) {
        topEl.innerHTML = `<div class="empty">No published posts tracked yet for ${esc(b.handle)}. Drop a tee in <code>1-inbox/</code> or Telegram to start.</div>`;
      } else {
        topEl.innerHTML = `<div class="tablewrap"><table><thead><tr><th>Post ID</th><th>Mode</th><th>Seller</th><th>Saves</th><th>Shares</th><th>Reach</th></tr></thead><tbody>${published
          .map(
            (p) => `<tr><td class="num">${esc(p.post_id)}</td><td><span class="pill s-${esc(p.content_pillar)}">${esc(p.content_pillar)}</span></td><td>${esc(p.seller_handle || "—")}</td><td class="num">${p.saves}</td><td class="num">${p.shares}</td><td class="num">${p.reach}</td></tr>`
          )
          .join("")}</tbody></table></div>`;
      }
    }
  };

  const renderPosts = () => {
    const queueEl = document.getElementById("posts-grid");
    if (!queueEl) return;
    const b = data.brands[activeBrand];
    let statusFilter = queueEl.dataset.statusFilter || "all";
    let modeFilter = queueEl.dataset.modeFilter || "all";

    const statusBar = document.getElementById("status-filters");
    const modeBar = document.getElementById("mode-filters");

    const drawFilters = () => {
      if (statusBar) {
        const statuses = ["all", "prepped", "drafted", "approved", "published", "rejected"];
        statusBar.innerHTML = statuses
          .map((s) => {
            const cnt = s === "all" ? b.posts.length : b.posts.filter((p) => p.status === s).length;
            return `<button type="button" data-sf="${s}" aria-pressed="${s === statusFilter}">${s.toUpperCase()}<span class="cnt">${cnt}</span></button>`;
          })
          .join("");
        statusBar.querySelectorAll("button").forEach((btn) =>
          btn.addEventListener("click", () => {
            statusFilter = btn.dataset.sf;
            queueEl.dataset.statusFilter = statusFilter;
            renderPosts();
          })
        );
      }
      if (modeBar) {
        const modes = ["all", "vault", "shoutout", "forsale", "drop_teaser"];
        modeBar.innerHTML = modes
          .map((m) => {
            const cnt = m === "all" ? b.posts.length : b.posts.filter((p) => p.content_pillar === m).length;
            return `<button type="button" data-mf="${m}" aria-pressed="${m === modeFilter}">${m.toUpperCase()}<span class="cnt">${cnt}</span></button>`;
          })
          .join("");
        modeBar.querySelectorAll("button").forEach((btn) =>
          btn.addEventListener("click", () => {
            modeFilter = btn.dataset.mf;
            queueEl.dataset.modeFilter = modeFilter;
            renderPosts();
          })
        );
      }
    };

    drawFilters();

    const filtered = b.posts.filter(
      (p) =>
        (statusFilter === "all" || p.status === statusFilter) &&
        (modeFilter === "all" || p.content_pillar === modeFilter)
    );

    if (!filtered.length) {
      queueEl.innerHTML = `<div class="empty">No posts matching the selected filters for ${esc(b.handle)}.</div>`;
    } else {
      queueEl.innerHTML = filtered
        .slice()
        .reverse()
        .map((p) => {
          const strip =
            p.thumbs && p.thumbs.length
              ? `<div class="strip">${p.thumbs.map((t) => `<img src="${esc(t)}" alt="${esc(p.post_id)}" loading="lazy">`).join("")}</div>`
              : "";
          return `<article class="card">
            <div class="card-top">
              <span class="ct">${esc(p.post_id)}</span>
              <div>
                <span class="pill s-${esc(p.content_pillar)}">${esc(p.content_pillar)}</span>
                <span class="pill s-${esc(p.status)}">${esc(p.status)}</span>
              </div>
            </div>
            <div class="cn">${esc(p.media_type)} · Seller: ${esc(p.seller_handle || "None")} · Sched: ${esc(p.scheduled_at || "Unscheduled")}</div>
            ${strip}
            <div class="tx">${esc(p.caption || "(caption not drafted yet)")}</div>
            ${p.first_comment ? `<div class="cn"><strong>First comment:</strong> ${esc(p.first_comment)}</div>` : ""}
            <div class="btn-row">
              <button type="button" class="copy" data-copy="${esc(p.caption || "")}">Copy Caption</button>
              <button type="button" class="copy" data-copy="${esc(p.first_comment || "")}">Copy First Comment</button>
            </div>
            <div class="ft">
              <span>Saves: ${p.saves} | Shares: ${p.shares} | Reach: ${p.reach}</span>
              <span>${esc(p.folder)}</span>
            </div>
          </article>`;
        })
        .join("");
      wireCopyButtons(queueEl);
    }

    const perfEl = document.getElementById("perf-table");
    if (perfEl) {
      const pub = b.posts
        .filter((p) => p.status === "published")
        .sort((x, y) => y.saves + y.shares - (x.saves + x.shares));
      perfEl.innerHTML = pub.length
        ? `<div class="tablewrap"><table><thead><tr><th>Post</th><th>Mode</th><th>Seller</th><th>Likes</th><th>Comments</th><th>Saves</th><th>Shares</th><th>Reach</th></tr></thead><tbody>${pub
            .map(
              (p) => `<tr><td class="num">${esc(p.post_id)}</td><td><span class="pill s-${esc(p.content_pillar)}">${esc(p.content_pillar)}</span></td><td>${esc(p.seller_handle || "—")}</td><td class="num">${p.likes}</td><td class="num">${p.comments}</td><td class="num">${p.saves}</td><td class="num">${p.shares}</td><td class="num">${p.reach}</td></tr>`
            )
            .join("")}</tbody></table></div>`
        : `<div class="empty">No published performance metrics synced yet.</div>`;
    }
  };

  const renderNetwork = () => {
    const tbody = document.getElementById("network-body");
    if (!tbody) return;
    const b = data.brands[activeBrand];
    const bar = document.getElementById("network-filters");
    let catFilter = tbody.dataset.catFilter || "all";
    const cats = ["all", "featured_seller", "aesthetic_inspiration", "collab_artist", "cross_brand"];

    if (bar) {
      bar.innerHTML = cats
        .map((c) => {
          const cnt = c === "all" ? b.collabs.length : b.collabs.filter((x) => x.category === c).length;
          return `<button type="button" data-cf="${c}" aria-pressed="${c === catFilter}">${c.replace("_", " ").toUpperCase()}<span class="cnt">${cnt}</span></button>`;
        })
        .join("");
      bar.querySelectorAll("button").forEach((btn) =>
        btn.addEventListener("click", () => {
          catFilter = btn.dataset.cf;
          tbody.dataset.catFilter = catFilter;
          renderNetwork();
        })
      );
    }

    const list = b.collabs.filter((x) => catFilter === "all" || x.category === catFilter);
    tbody.innerHTML = list.length
      ? list
          .map(
            (c) => `<tr>
              <td><strong>@${esc(c.handle)}</strong></td>
              <td>${esc(c.category)}</td>
              <td>${esc(c.relationship)}</td>
              <td><span class="pill s-${esc(c.status)}">${esc(c.status)}</span></td>
              <td class="num">${c.posts_credited || 0}</td>
              <td class="num">${esc(c.story_reposts || "0")}</td>
              <td>${esc(c.notes)}</td>
            </tr>`
          )
          .join("")
      : `<tr><td colspan="7">No records in this category.</td></tr>`;
  };

  const renderBrandDocs = () => {
    const host = document.getElementById("brand-docs");
    if (!host) return;
    const b = data.brands[activeBrand];
    const sections = [
      ["Brand Voice", b.docs.brand_voice],
      ["House Rules", b.docs.house_rules],
      ["Style Examples & Swipe File", b.docs.style_examples],
      ["Reply Bank", b.docs.reply_bank],
      ["Outreach DM Templates", b.docs.dm_templates],
    ];
    host.innerHTML = sections
      .map(
        ([title, content]) => `<section class="doc">
          <div class="card-top" style="margin-bottom:10px">
            <h2 style="margin:0">${esc(title)}</h2>
            <button type="button" class="copy" data-copy="${esc(content)}">Copy Section</button>
          </div>
          <pre>${esc(content || "(empty)")}</pre>
        </section>`
      )
      .join("");
    wireCopyButtons(host);
  };

  const renderAll = () => {
    renderHeader();
    renderOverview();
    renderPosts();
    renderNetwork();
    renderBrandDocs();
  };

  renderAll();
})();
