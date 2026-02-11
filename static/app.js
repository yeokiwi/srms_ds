document.addEventListener("DOMContentLoaded", () => {
  const form = document.getElementById("scan-form");
  const urlInput = document.getElementById("url-input");
  const scanBtn = document.getElementById("scan-btn");
  const urlError = document.getElementById("url-error");
  const progressSection = document.getElementById("progress-section");
  const progressFill = document.getElementById("progress-fill");
  const progressText = document.getElementById("progress-text");
  const errorSection = document.getElementById("error-section");
  const errorMessage = document.getElementById("error-message");
  const resultsSection = document.getElementById("results-section");
  const summaryText = document.getElementById("summary-text");
  const analysisWindow = document.getElementById("analysis-window");
  const metaScanDate = document.getElementById("meta-scan-date");
  const metaPages = document.getElementById("meta-pages");
  const metaStatus = document.getElementById("meta-status");
  const findingsContainer = document.getElementById("findings-container");
  const emptyState = document.getElementById("empty-state");
  const limitationsCard = document.getElementById("limitations-card");
  const limitationsList = document.getElementById("limitations-list");
  const exportJsonBtn = document.getElementById("export-json-btn");

  let currentResult = null;
  let activeCategory = "all";
  let activeConfidence = "all";

  // URL validation
  function isValidUrl(str) {
    const s = str.trim();
    if (!s) return false;
    // Simple check: allow domains like "example.com" or full URLs
    const pattern = /^(https?:\/\/)?([a-zA-Z0-9-]+\.)+[a-zA-Z]{2,}(\/.*)?$/;
    return pattern.test(s);
  }

  function showError(msg) {
    urlError.textContent = msg;
    urlError.style.display = "block";
  }

  function hideError() {
    urlError.style.display = "none";
  }

  function setLoading(loading) {
    scanBtn.disabled = loading;
    scanBtn.querySelector(".btn-text").style.display = loading ? "none" : "";
    scanBtn.querySelector(".btn-loading").style.display = loading ? "" : "none";
    urlInput.disabled = loading;
  }

  function hideAllSections() {
    progressSection.style.display = "none";
    errorSection.style.display = "none";
    resultsSection.style.display = "none";
  }

  function showProgress(msg, pct) {
    progressSection.style.display = "block";
    progressText.textContent = msg;
    progressFill.style.width = pct + "%";
  }

  function showErrorSection(msg) {
    hideAllSections();
    errorSection.style.display = "block";
    errorMessage.textContent = msg;
  }

  // Confidence badge class
  function confidenceClass(confidence) {
    if (confidence === "Confirmed Recent") return "badge-confirmed";
    if (confidence === "Likely Recent") return "badge-likely";
    if (confidence === "Possibly Recent") return "badge-possibly";
    return "";
  }

  // Short category label
  function shortCategory(cat) {
    const map = {
      "Announcements & News": "Announcements",
      "Product/Service Updates": "Product",
      "Pricing & Plan Changes": "Pricing",
      "Policy & Legal Updates": "Policy",
      "Content & Resource Updates": "Content",
    };
    return map[cat] || cat;
  }

  // Sanitize text for HTML rendering
  function escapeHtml(text) {
    const div = document.createElement("div");
    div.textContent = text;
    return div.innerHTML;
  }

  // Render a single finding card
  function renderFinding(finding, idx) {
    const titleHtml = finding.source_url
      ? `<a href="${escapeHtml(finding.source_url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(finding.title)}</a>`
      : escapeHtml(finding.title);

    const dateHtml = finding.date_found
      ? `<div class="finding-date">Date: ${escapeHtml(finding.date_found)}</div>`
      : "";

    return `
      <div class="finding-card" data-category="${escapeHtml(finding.category)}" data-confidence="${escapeHtml(finding.confidence)}">
        <div class="finding-header">
          <div class="finding-title">${titleHtml}</div>
          <div class="finding-badges">
            <span class="badge badge-category">${escapeHtml(shortCategory(finding.category))}</span>
            <span class="badge ${confidenceClass(finding.confidence)}">${escapeHtml(finding.confidence)}</span>
          </div>
        </div>
        ${dateHtml}
        <div class="finding-description">${escapeHtml(finding.description)}</div>
        ${finding.evidence ? `
          <div class="finding-evidence">
            <button class="evidence-toggle" onclick="toggleEvidence(this)">Show evidence</button>
            <div class="evidence-content">${escapeHtml(finding.evidence)}</div>
          </div>
        ` : ""}
      </div>
    `;
  }

  // Toggle evidence visibility
  window.toggleEvidence = function (btn) {
    const content = btn.nextElementSibling;
    const visible = content.classList.toggle("visible");
    btn.textContent = visible ? "Hide evidence" : "Show evidence";
  };

  // Apply filters
  function applyFilters() {
    if (!currentResult || !currentResult.findings) return;

    const cards = findingsContainer.querySelectorAll(".finding-card");
    let visibleCount = 0;

    cards.forEach((card) => {
      const cat = card.dataset.category;
      const conf = card.dataset.confidence;
      const catMatch = activeCategory === "all" || cat === activeCategory;
      const confMatch = activeConfidence === "all" || conf === activeConfidence;
      const show = catMatch && confMatch;
      card.style.display = show ? "" : "none";
      if (show) visibleCount++;
    });

    emptyState.style.display = visibleCount === 0 ? "block" : "none";
  }

  // Set up filter buttons
  document.querySelectorAll("[data-category]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-category]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      activeCategory = btn.dataset.category;
      applyFilters();
    });
  });

  document.querySelectorAll("[data-confidence]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-confidence]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      activeConfidence = btn.dataset.confidence;
      applyFilters();
    });
  });

  // Render full results
  function renderResults(result) {
    currentResult = result;
    hideAllSections();
    resultsSection.style.display = "block";

    // Summary
    summaryText.textContent = result.summary || "No summary available.";
    analysisWindow.textContent = result.analysis_window || "";
    metaScanDate.textContent = `Scanned: ${result.scan_date}`;
    metaPages.textContent = `Pages analyzed: ${result.pages_analyzed}`;
    metaStatus.textContent = "";

    // Reset filters
    activeCategory = "all";
    activeConfidence = "all";
    document.querySelectorAll("[data-category], [data-confidence]").forEach((b) => {
      b.classList.toggle("active", b.dataset.category === "all" || b.dataset.confidence === "all");
    });

    // Findings
    findingsContainer.innerHTML = "";
    if (result.findings && result.findings.length > 0) {
      emptyState.style.display = "none";

      // Sort: Confirmed first, then Likely, then Possibly
      const order = { "Confirmed Recent": 0, "Likely Recent": 1, "Possibly Recent": 2 };
      const sorted = [...result.findings].sort(
        (a, b) => (order[a.confidence] ?? 3) - (order[b.confidence] ?? 3)
      );

      sorted.forEach((finding, idx) => {
        findingsContainer.innerHTML += renderFinding(finding, idx);
      });
    } else {
      emptyState.style.display = "block";
    }

    // Limitations
    if (result.limitations && result.limitations.length > 0) {
      limitationsCard.style.display = "block";
      limitationsList.innerHTML = result.limitations
        .map((l) => `<li>${escapeHtml(l)}</li>`)
        .join("");
    } else {
      limitationsCard.style.display = "none";
    }
  }

  // Export JSON
  exportJsonBtn.addEventListener("click", () => {
    if (!currentResult) return;
    const blob = new Blob([JSON.stringify(currentResult, null, 2)], {
      type: "application/json",
    });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `website-scan-${currentResult.scan_date || "results"}.json`;
    a.click();
    URL.revokeObjectURL(url);
  });

  // Form submission
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    hideError();

    const url = urlInput.value.trim();
    if (!url) {
      showError("Please enter a website URL.");
      return;
    }
    if (!isValidUrl(url)) {
      showError("Please enter a valid website URL (e.g., example.com or https://example.com).");
      return;
    }

    // Get focus areas
    const focusChecked = Array.from(document.querySelectorAll('input[name="focus"]:checked'))
      .map((cb) => cb.value);

    hideAllSections();
    setLoading(true);

    // Simulated progress (real progress would use WebSocket)
    showProgress("Connecting to website...", 10);
    const progressSteps = [
      { msg: "Crawling pages...", pct: 25, delay: 2000 },
      { msg: "Extracting content...", pct: 45, delay: 4000 },
      { msg: "Analyzing with LLM...", pct: 65, delay: 3000 },
      { msg: "Generating report...", pct: 85, delay: 5000 },
    ];

    let progressTimer;
    let stepIdx = 0;
    progressTimer = setInterval(() => {
      if (stepIdx < progressSteps.length) {
        showProgress(progressSteps[stepIdx].msg, progressSteps[stepIdx].pct);
        stepIdx++;
      }
    }, 3000);

    try {
      const response = await fetch("/api/scan", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url, focus: focusChecked }),
      });

      clearInterval(progressTimer);

      if (response.status === 429) {
        showErrorSection("Rate limit exceeded. Please wait before scanning again.");
        setLoading(false);
        return;
      }

      const data = await response.json();

      if (data.status === "error") {
        showErrorSection(data.error || "An unknown error occurred.");
      } else {
        showProgress("Complete!", 100);
        if (data.status === "cached") {
          metaStatus.textContent = "Cached result";
        }
        setTimeout(() => renderResults(data.result), 500);
      }
    } catch (err) {
      clearInterval(progressTimer);
      showErrorSection("Network error. Please check your connection and try again.");
    } finally {
      setLoading(false);
    }
  });
});
