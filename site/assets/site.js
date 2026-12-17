(function () {
  "use strict";

  var config = window.SITE_CONFIG || {};
  var placeholder = String(config.domain || "").indexOf("PLACEHOLDER") !== -1;

  function fill(selector, text) {
    var nodes = document.querySelectorAll(selector);
    for (var i = 0; i < nodes.length; i += 1) {
      nodes[i].textContent = text;
    }
  }

  fill("[data-site-domain]", placeholder ? "this site (domain to be announced)" : config.domain);

  var supportNodes = document.querySelectorAll("[data-support-email]");
  for (var i = 0; i < supportNodes.length; i += 1) {
    if (placeholder || !config.supportEmail) {
      supportNodes[i].textContent = "the support address published here at launch";
    } else {
      var link = document.createElement("a");
      link.href = "mailto:" + config.supportEmail;
      link.textContent = config.supportEmail;
      supportNodes[i].textContent = "";
      supportNodes[i].appendChild(link);
    }
  }

  var slot = document.getElementById("download-slot");
  if (!slot) {
    return;
  }

  function disabled(message) {
    slot.textContent = "";
    var button = document.createElement("button");
    button.type = "button";
    button.className = "download-button";
    button.disabled = true;
    button.setAttribute("aria-describedby", "download-status");
    button.textContent = "Download not yet available";
    var status = document.createElement("p");
    status.id = "download-status";
    status.textContent = message;
    slot.appendChild(button);
    slot.appendChild(status);
  }

  function formatSize(bytes) {
    if (typeof bytes !== "number") {
      return "to be published with the release";
    }
    return (bytes / 1048576).toFixed(1) + " MB (" + bytes + " bytes)";
  }

  function render(manifest) {
    fill("[data-release-version]", manifest.version || "to be announced");
    fill("[data-release-filename]", manifest.installer_filename || "to be announced");
    fill("[data-release-sha256]", manifest.sha256 || "to be published with the release");
    fill("[data-release-size]", formatSize(manifest.size_bytes));

    var gateOpen =
      config.downloadEnabled === true &&
      config.repoPrivateConfirmed === true &&
      manifest.download_enabled === true &&
      !placeholder &&
      typeof manifest.sha256 === "string" &&
      /^[0-9a-f]{64}$/.test(manifest.sha256) &&
      typeof manifest.size_bytes === "number" &&
      typeof manifest.installer_filename === "string";

    if (!gateOpen) {
      disabled(
        "The installer is not downloadable yet. Downloads open here, on " +
          "this site only, once the release checklist is complete."
      );
      return;
    }

    slot.textContent = "";
    var link = document.createElement("a");
    link.className = "download-button";
    link.href =
      String(config.downloadBaseUrl).replace(/\/$/, "") +
      "/" +
      encodeURIComponent(manifest.installer_filename);
    link.textContent = "Download Claims Mailer " + manifest.version + " for Windows";
    slot.appendChild(link);
  }

  fetch("release-manifest.json", { credentials: "same-origin" })
    .then(function (response) {
      if (!response.ok) {
        throw new Error("manifest unavailable");
      }
      return response.json();
    })
    .then(render)
    .catch(function () {
      disabled("Release details could not be loaded, so the download stays closed.");
    });
})();
