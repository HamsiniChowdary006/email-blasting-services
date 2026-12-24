(function () {
  var key = "claims-mailer-theme";
  var stored = null;
  try {
    stored = window.localStorage.getItem(key);
  } catch (error) {
    stored = null;
  }
  if (stored === "dark") {
    document.documentElement.setAttribute("data-theme", "dark");
  }
  function syncToggle() {
    var dark = document.documentElement.getAttribute("data-theme") === "dark";
    document.querySelectorAll("[data-theme-toggle]").forEach(function (button) {
      button.setAttribute("aria-pressed", dark ? "true" : "false");
      button.textContent = dark ? "Light mode" : "Dark mode";
    });
  }
  document.addEventListener("DOMContentLoaded", function () {
    syncToggle();
    document.querySelectorAll("[data-theme-toggle]").forEach(function (button) {
      button.addEventListener("click", function () {
        var dark = document.documentElement.getAttribute("data-theme") === "dark";
        if (dark) {
          document.documentElement.removeAttribute("data-theme");
        } else {
          document.documentElement.setAttribute("data-theme", "dark");
        }
        try {
          window.localStorage.setItem(key, dark ? "light" : "dark");
        } catch (error) {}
        syncToggle();
      });
    });
  });
})();

(function () {
  var buttons = document.querySelectorAll("[data-copy-target]");
  buttons.forEach(function (button) {
    button.addEventListener("click", function () {
      var target = document.getElementById(button.getAttribute("data-copy-target"));
      if (!target || !navigator.clipboard) {
        return;
      }
      navigator.clipboard.writeText(target.textContent.trim()).then(function () {
        var status = button.parentElement.querySelector(".copy-status");
        if (status) {
          status.textContent = "Copied.";
        }
      }).catch(function () {});
    });
  });
})();

(function () {
  var region = document.getElementById("dashboard-live");
  if (!region) {
    return;
  }
  function refresh() {
    fetch("/dashboard/fragment", { headers: { Accept: "text/html" } })
      .then(function (response) {
        return response.ok ? response.text() : null;
      })
      .then(function (html) {
        if (html !== null) {
          region.innerHTML = html;
        }
      })
      .catch(function () {});
  }
  setInterval(refresh, 15000);
})();

(function () {
  document.addEventListener("DOMContentLoaded", function () {
    if (document.querySelector(".nav-current")) {
      return;
    }
    document.querySelectorAll(".primary-nav a.nav-link").forEach(function (link) {
      if (link.getAttribute("href") === window.location.pathname) {
        link.classList.add("nav-current");
        link.setAttribute("aria-current", "page");
      }
    });
  });
})();

(function () {
  var marker = document.querySelector("[data-verification-poll]");
  if (!marker) {
    return;
  }
  var signature = marker.getAttribute("data-signature");
  var polling = false;
  function poll() {
    if (polling || document.hidden) {
      return;
    }
    polling = true;
    var body = new FormData();
    body.append("csrf_token", marker.getAttribute("data-csrf-token") || "");
    fetch("/setup/verification-status", { method: "POST", body: body })
      .then(function (response) {
        return response.ok ? response.json() : null;
      })
      .then(function (payload) {
        if (payload && payload.signature !== signature) {
          window.location.reload();
        }
      })
      .catch(function () {})
      .finally(function () {
        polling = false;
      });
  }
  setInterval(poll, 10000);
})();
