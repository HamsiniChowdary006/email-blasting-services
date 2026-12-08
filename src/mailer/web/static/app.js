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
