document.addEventListener("click", async (event) => {
  const button = event.target.closest("button.copy");
  if (!button) return;
  try {
    await navigator.clipboard.writeText(button.dataset.copy);
    button.textContent = "已复制";
  } catch {
    button.textContent = "复制失败，请手动选中";
  }
  setTimeout(() => { button.textContent = "复制"; }, 2000);
});
