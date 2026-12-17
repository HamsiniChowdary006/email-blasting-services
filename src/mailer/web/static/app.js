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
