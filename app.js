(() => {
  "use strict";

  // Show "NEW" badges/dots for plugins and contributors added within this many days.
  const NEW_BADGE_DAYS = 14;

  const state = {
    plugins: [],
    filtered: [],
    loaded: false,
    selectedContributor: "",
    sources: [],
    pluginCounts: new Map(),
    newPluginContributors: new Set(),
  };

  const els = {
    themeToggle: document.getElementById("theme-toggle"),
    search: document.getElementById("search-input"),
    contributorFilter: document.getElementById("contributor-filter"),
    sortSelect: document.getElementById("sort-select"),
    grid: document.getElementById("plugin-grid"),
    fallback: document.getElementById("plugin-fallback"),
    emptyState: document.getElementById("empty-state"),
    resetBtn: document.getElementById("reset-filters-btn"),
    resultsCount: document.getElementById("results-count"),
    statContributors: document.getElementById("stat-contributors"),
    statPlugins: document.getElementById("stat-plugins"),
    statRepos: document.getElementById("stat-repos"),
    statUpdated: document.getElementById("stat-updated"),
    sidebar: document.querySelector(".contributors-sidebar"),
    sidebarToggle: document.getElementById("sidebar-toggle"),
    sidebarToggleText: document.getElementById("sidebar-toggle-text"),
    sidebarCount: document.getElementById("sidebar-count"),
    sidebarSearch: document.getElementById("contributor-search"),
    sidebarList: document.getElementById("contributors-sidebar-list"),
  };

  function initTheme() {
    const saved = localStorage.getItem("theme");
    if (saved === "light") {
      document.body.classList.remove("dark-mode");
      document.body.classList.add("light-mode");
    } else if (saved === "dark") {
      document.body.classList.remove("light-mode");
      document.body.classList.add("dark-mode");
    } else if (window.matchMedia && window.matchMedia("(prefers-color-scheme: light)").matches) {
      document.body.classList.remove("dark-mode");
      document.body.classList.add("light-mode");
    }

    els.themeToggle.addEventListener("click", () => {
      const isDark = document.body.classList.contains("dark-mode");
      document.body.classList.toggle("dark-mode", !isDark);
      document.body.classList.toggle("light-mode", isDark);
      localStorage.setItem("theme", isDark ? "light" : "dark");
    });
  }

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function formatDate(iso) {
    if (!iso) return "Unknown";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso;
    return d.toLocaleDateString(undefined, {
      year: "numeric",
      month: "short",
      day: "numeric",
    });
  }

  function parseDateUtcMs(dateStr) {
    if (!dateStr || typeof dateStr !== "string") return null;
    const trimmed = dateStr.trim();
    if (!trimmed) return null;
    const normalized = /^\d{4}-\d{2}-\d{2}$/.test(trimmed) ? `${trimmed}T00:00:00Z` : trimmed;
    const ms = Date.parse(normalized);
    return Number.isNaN(ms) ? null : ms;
  }

  function isWithinDays(dateStr, days = NEW_BADGE_DAYS) {
    const ms = parseDateUtcMs(dateStr);
    if (ms === null) return false;
    const diffMs = Date.now() - ms;
    return diffMs >= -86400000 && diffMs <= days * 86400000;
  }

  function getSourcesFromDom() {
    const items = [];
    els.sidebarList.querySelectorAll(".sidebar-item").forEach((li) => {
      const btn = li.querySelector(".contributor-btn");
      const ext = li.querySelector(".contributor-ext");
      if (!btn || !ext) return;
      const name = btn.getAttribute("data-contributor") || "";
      if (!name) return;
      items.push({ name, url: ext.getAttribute("href") || "#" });
    });
    return items;
  }

  function updateMobileToggleLabel() {
    const total = state.sources.length || 29;
    if (state.selectedContributor) {
      const count = state.pluginCounts.get(state.selectedContributor);
      const suffix = count != null ? ` (${count})` : "";
      els.sidebarToggleText.textContent = `Contributor: ${state.selectedContributor}${suffix}`;
    } else {
      els.sidebarToggleText.textContent = `Contributors (${total})`;
    }
  }

  function setActiveSidebarState() {
    const active = state.selectedContributor;
    els.sidebarList.querySelectorAll(".contributor-btn").forEach((btn) => {
      const val = btn.getAttribute("data-contributor") || "";
      const isMatch = val === active;
      btn.classList.toggle("is-active", isMatch);
      btn.setAttribute("aria-pressed", isMatch ? "true" : "false");
    });
    updateMobileToggleLabel();
  }

  function setSelectedContributor(name, closeMobile = false) {
    state.selectedContributor = name || "";
    if (els.contributorFilter.value !== state.selectedContributor) {
      els.contributorFilter.value = state.selectedContributor;
    }
    setActiveSidebarState();
    applyFilters();

    if (closeMobile && window.innerWidth <= 900) {
      els.sidebar.classList.remove("is-open");
      els.sidebarToggle.setAttribute("aria-expanded", "false");
    }
  }

  function renderSidebar() {
    const totalPlugins = state.plugins.length;
    const totalSources = state.sources.length;
    els.sidebarCount.textContent = String(totalSources);
    els.statContributors.textContent = String(totalSources);

    const allBadge = state.loaded
      ? `<span class="count-badge count-badge-all">${totalPlugins}</span>`
      : `<span class="count-badge count-badge-all" hidden></span>`;

    const rows = [
      `<li class="sidebar-item" data-name="">
        <button type="button" class="contributor-btn${state.selectedContributor === "" ? " is-active" : ""}" data-contributor="" aria-pressed="${state.selectedContributor === "" ? "true" : "false"}">
          <span class="contributor-name">All Contributors</span>
          ${allBadge}
        </button>
      </li>`,
    ];

    for (const s of state.sources) {
      const count = state.pluginCounts.get(s.name);
      const badge = state.loaded
        ? `<span class="count-badge">${count || 0}</span>`
        : `<span class="count-badge" hidden></span>`;
      const isActive = state.selectedContributor === s.name;
      const isNewContributor = isWithinDays(s.added);
      const hasNewPlugin = state.loaded && state.newPluginContributors.has(s.name);
      const indicator = isNewContributor
        ? `<span class="new-pill" title="New contributor added ${escapeHtml(s.added)}">NEW</span>`
        : hasNewPlugin
          ? `<span class="new-dot" title="Has newly added plugins (last ${NEW_BADGE_DAYS} days)" aria-label="Has newly added plugins"></span>`
          : "";
      rows.push(
        `<li class="sidebar-item" data-name="${escapeHtml(s.name.toLowerCase())}">
          <button type="button" class="contributor-btn${isActive ? " is-active" : ""}" data-contributor="${escapeHtml(s.name)}" aria-pressed="${isActive ? "true" : "false"}">
            <span class="contributor-name-wrap">
              <span class="contributor-name">${escapeHtml(s.name)}</span>
              ${indicator}
            </span>
            ${badge}
          </button>
          <a class="contributor-ext" href="${escapeHtml(s.url)}" target="_blank" rel="noopener noreferrer" title="Open ${escapeHtml(s.name)} on GitHub" aria-label="Open ${escapeHtml(s.name)} on GitHub">↗</a>
        </li>`
      );
    }

    els.sidebarList.innerHTML = rows.join("");
    filterSidebarList();
    updateMobileToggleLabel();
  }

  function filterSidebarList() {
    const q = (els.sidebarSearch.value || "").trim().toLowerCase();
    els.sidebarList.querySelectorAll(".sidebar-item").forEach((li) => {
      const name = li.getAttribute("data-name");
      if (!name) {
        // Keep "All Contributors" pinned when search is empty, hide only if searching with no match
        li.hidden = false;
        return;
      }
      li.hidden = Boolean(q && !name.includes(q));
    });
  }

  function renderContributorOptions() {
    const options = ['<option value="">All Contributors</option>'];
    const names = state.sources.map((s) => s.name);
    for (const key of state.pluginCounts.keys()) {
      if (!names.includes(key)) names.push(key);
    }
    names.sort((a, b) => a.localeCompare(b));
    for (const name of names) {
      const count = state.pluginCounts.get(name);
      const label = state.loaded ? `${name} (${count || 0})` : name;
      options.push(`<option value="${escapeHtml(name)}">${escapeHtml(label)}</option>`);
    }
    els.contributorFilter.innerHTML = options.join("");
    els.contributorFilter.value = state.selectedContributor;
  }

  function applyFilters() {
    if (!state.loaded) return;
    const query = els.search.value.trim().toLowerCase();
    const contributor = state.selectedContributor;
    const sortBy = els.sortSelect.value;

    let list = state.plugins.filter((p) => {
      if (contributor && (p.contributor || p.author) !== contributor) return false;
      if (!query) return true;
      const haystack = [
        p.name,
        p.purpose,
        p.author,
        p.contributor,
        p.repo,
        p.path,
      ]
        .join(" ")
        .toLowerCase();
      return haystack.includes(query);
    });

    list = list.slice().sort((a, b) => {
      switch (sortBy) {
        case "name-desc":
          return (b.name || "").localeCompare(a.name || "");
        case "updated-desc": {
          const tb = Date.parse(b.pushed_at || b.date_written || 0) || 0;
          const ta = Date.parse(a.pushed_at || a.date_written || 0) || 0;
          return tb - ta || (a.name || "").localeCompare(b.name || "");
        }
        case "newest-added": {
          const tb = parseDateUtcMs(b.first_seen) ?? -1;
          const ta = parseDateUtcMs(a.first_seen) ?? -1;
          return tb - ta || (a.name || "").localeCompare(b.name || "");
        }
        case "author-asc":
          return (a.contributor || a.author || "").localeCompare(b.contributor || b.author || "")
            || (a.name || "").localeCompare(b.name || "");
        case "name-asc":
        default:
          return (a.name || "").localeCompare(b.name || "");
      }
    });

    state.filtered = list;
    renderPlugins(list);
  }

  function renderPlugins(list) {
    const total = state.plugins.length;
    els.resultsCount.textContent =
      list.length === total
        ? `${total.toLocaleString()} plugin${total === 1 ? "" : "s"}`
        : `${list.length.toLocaleString()} of ${total.toLocaleString()} plugins`;

    if (list.length === 0) {
      els.grid.innerHTML = "";
      els.emptyState.hidden = false;
      return;
    }

    els.emptyState.hidden = true;
    const html = list.map((p) => {
      const version = p.version ? `<span class="version-badge">v${escapeHtml(p.version)}</span>` : "";
      const newBadge = isWithinDays(p.first_seen)
        ? `<span class="new-badge" title="First seen ${escapeHtml(p.first_seen)}">NEW</span>`
        : "";
      const purpose = p.purpose ? escapeHtml(p.purpose) : "No description provided in plugin header.";
      const authorLabel = p.contributor && p.author && p.contributor.toLowerCase() !== p.author.toLowerCase()
        ? `${escapeHtml(p.author)} (${escapeHtml(p.contributor)})`
        : escapeHtml(p.contributor || p.author || "Unknown");
      const updated = formatDate(p.pushed_at || p.date_written);
      const repoName = escapeHtml(p.repo || "");
      const htmlUrl = escapeHtml(p.html_url || "#");
      const rawUrl = escapeHtml(p.raw_url || "#");
      const fileName = escapeHtml((p.path || "plugin.xml").split("/").pop());

      return `
        <article class="plugin-card">
          <div class="plugin-card-head">
            <h3 class="plugin-title">${escapeHtml(p.name || fileName)}</h3>
            ${(newBadge || version) ? `<div class="plugin-badges">${newBadge}${version}</div>` : ""}
          </div>
          <p class="plugin-purpose" title="${purpose}">${purpose}</p>
          <div class="plugin-meta">
            <span><strong>By:</strong> ${authorLabel}</span>
            <span><strong>Repo:</strong> ${repoName}</span>
            <span><strong>Updated:</strong> ${escapeHtml(updated)}</span>
          </div>
          <div class="plugin-actions">
            <a class="btn btn-secondary" href="${htmlUrl}" target="_blank" rel="noopener noreferrer">View on GitHub</a>
            <a class="btn btn-primary" href="${rawUrl}" target="_blank" rel="noopener noreferrer" download="${fileName}">Raw .xml</a>
          </div>
        </article>
      `;
    });

    els.grid.innerHTML = html.join("");
  }

  async function loadPlugins() {
    try {
      const resp = await fetch("plugins.json", { cache: "no-store" });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      if (!data || !Array.isArray(data.plugins) || data.plugins.length === 0) {
        throw new Error("Empty plugin index");
      }

      state.plugins = data.plugins;
      state.loaded = true;
      state.pluginCounts = new Map();
      state.newPluginContributors = new Set();
      for (const p of state.plugins) {
        const key = p.contributor || p.author || "Unknown";
        state.pluginCounts.set(key, (state.pluginCounts.get(key) || 0) + 1);
        if (isWithinDays(p.first_seen)) {
          state.newPluginContributors.add(key);
        }
      }

      if (data.stats) {
        if (data.stats.contributors_total != null) {
          els.statContributors.textContent = String(data.stats.contributors_total);
        }
        els.statPlugins.textContent = Number(data.stats.plugins_indexed ?? data.plugins.length).toLocaleString();
        els.statRepos.textContent = Number(data.stats.repos_scanned ?? 0).toLocaleString();
      } else {
        els.statPlugins.textContent = data.plugins.length.toLocaleString();
      }
      els.statUpdated.textContent = formatDate(data.generated_at);

      els.fallback.hidden = true;
      renderSidebar();
      renderContributorOptions();
      applyFilters();
    } catch (_err) {
      state.loaded = false;
      els.fallback.hidden = false;
      els.emptyState.hidden = true;
      els.grid.innerHTML = "";
      els.resultsCount.textContent = "Index pending";
      renderContributorOptions();
    }
  }

  async function syncContributorsFromSources() {
    try {
      const resp = await fetch("sources.json", { cache: "no-store" });
      if (!resp.ok) return;
      const data = await resp.json();
      if (!data || !Array.isArray(data.sources) || data.sources.length === 0) return;
      state.sources = data.sources.map((s) => ({ name: s.name, url: s.url, added: s.added || "" }));
      renderSidebar();
      renderContributorOptions();
    } catch (_err) {
      // Keep the static HTML contributor list as fallback.
    }
  }

  function bindEvents() {
    els.search.addEventListener("input", applyFilters);
    els.contributorFilter.addEventListener("change", () => {
      setSelectedContributor(els.contributorFilter.value, false);
    });
    els.sortSelect.addEventListener("change", applyFilters);
    els.resetBtn.addEventListener("click", () => {
      els.search.value = "";
      els.sortSelect.value = "name-asc";
      setSelectedContributor("", false);
    });

    els.sidebarList.addEventListener("click", (e) => {
      const btn = e.target.closest(".contributor-btn");
      if (!btn) return;
      const name = btn.getAttribute("data-contributor") || "";
      setSelectedContributor(name, true);
    });

    els.sidebarSearch.addEventListener("input", filterSidebarList);

    els.sidebarToggle.addEventListener("click", () => {
      const isOpen = els.sidebar.classList.toggle("is-open");
      els.sidebarToggle.setAttribute("aria-expanded", isOpen ? "true" : "false");
    });
  }

  state.sources = getSourcesFromDom();
  initTheme();
  bindEvents();
  renderSidebar();
  renderContributorOptions();
  syncContributorsFromSources();
  loadPlugins();
})();
