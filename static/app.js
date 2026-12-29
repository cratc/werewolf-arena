const health = document.querySelector("#health");
const createButton = document.querySelector("#create");
const result = document.querySelector("#result");

async function request(path, options) {
  const response = await fetch(path, options);
  if (!response.ok) throw new Error(`请求失败：${response.status}`);
  return response.json();
}

request("/health")
  .then(() => {
    health.textContent = "服务在线";
    health.classList.add("online");
  })
  .catch(() => {
    health.textContent = "服务暂不可用";
  });

createButton.addEventListener("click", async () => {
  createButton.disabled = true;
  result.textContent = "正在创建…";
  try {
    const game = await request("/api/games", { method: "POST" });
    const link = document.createElement("a");
    link.href = `/api/games/${encodeURIComponent(game.id)}`;
    link.textContent = `查看对局记录 ${game.id.slice(0, 8)} →`;
    result.replaceChildren("已保存。", link);
    createButton.hidden = true;
  } catch {
    result.textContent = "创建失败，请检查服务后重试。";
    createButton.disabled = false;
  }
});
