(function () {
  const button = document.getElementById("observeBtn");
  const status = document.getElementById("observeStatus");
  if (!button || !status || typeof apiFetch !== "function") return;
  button.addEventListener("click", async () => {
    status.textContent = "Checking the printer...";
    try {
      const data = await apiFetch("/api/observe/status");
      const state = data.state || "UNKNOWN";
      const link = data.status || "unavailable";
      status.textContent = `${link}. Printer state: ${state}. This is not a confirmed print result.`;
    } catch (err) {
      status.textContent = err.message;
    }
  });
})();
