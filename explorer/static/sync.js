function watchSync(update, unavailable) {
  async function poll() {
    try {
      if (!document.hidden) {
        const response = await fetch("/api/sync");
        if (response.ok) await update(await response.json());
        else if (response.status === 503) unavailable?.();
      }
    } catch {
      // Keep the current view when a request or rebuild fails.
    } finally {
      window.setTimeout(poll, 5000);
    }
  }
  window.setTimeout(poll, 5000);
}
