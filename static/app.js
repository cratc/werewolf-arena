const health = document.querySelector("#health");
const createButton = document.querySelector("#create");
const result = document.querySelector("#result");

async function request(path, { method = "GET", body } = {}) {
  const options = { method };
  if (body !== undefined) {
    options.headers = { "Content-Type": "application/json" };
    options.body = JSON.stringify(body);
  }
  const response = await fetch(path, options);
  if (!response.ok) {
    const { detail } = await response.json().catch(() => ({}));
    const message = Array.isArray(detail)
      ? detail.map(issue => `${issue.loc.at(-1)}：${issue.msg}`).join("；")
      : detail;
    throw new Error(message || `请求失败：HTTP ${response.status}`);
  }
  if (response.status === 204) return;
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

const profilesPath = "/api/model-profiles";
const bindingsPath = "/api/seat-bindings";
const tabs = [...document.querySelectorAll('[role="tab"]')];
const configStatus = document.querySelector("#config-status");
const retry = document.querySelector("#retry");
const profileList = document.querySelector("#profile-list");
const profileTemplate = document.querySelector("#profile-template");
const emptyProfiles = document.querySelector("#empty-profiles");
const seatList = document.querySelector("#seat-list");
const bindingStatus = document.querySelector("#binding-status");
const dialog = document.querySelector("#profile-dialog");
const form = document.querySelector("#profile-form");
const formError = document.querySelector("#form-error");
const saveButton = form.querySelector('[type="submit"]');

function profilePath(id) {
  return `${profilesPath}/${encodeURIComponent(id)}`;
}

function feedback(element, text, state = "") {
  element.textContent = text;
  element.dataset.state = state;
}

tabs.forEach((tab, index) => {
  tab.addEventListener("click", () => {
    for (const item of tabs) {
      const active = item === tab;
      item.setAttribute("aria-selected", active);
      item.tabIndex = active ? 0 : -1;
      document.getElementById(item.getAttribute("aria-controls")).hidden = !active;
    }
    if (tab.id === "config-tab" && !seatList.childElementCount) loadConfig();
  });
  tab.addEventListener("keydown", event => {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    event.preventDefault();
    const offset = event.key === "ArrowRight" ? 1 : -1;
    const next = tabs[(index + offset + tabs.length) % tabs.length];
    next.focus();
    next.click();
  });
});

async function loadConfig() {
  retry.hidden = true;
  feedback(configStatus, "正在读取配置…");
  try {
    const [profiles, bindings] = await Promise.all([request(profilesPath), request(bindingsPath)]);
    profileList.replaceChildren(...profiles.map(profileRow));
    emptyProfiles.hidden = profiles.length > 0;
    seatList.replaceChildren(...bindings.map(binding => seatField(binding, profiles)));
    feedback(configStatus, "");
    feedback(bindingStatus, "更改后自动保存");
  } catch (error) {
    feedback(configStatus, `读取配置失败：${error.message}`, "error");
    retry.hidden = false;
  }
}

retry.addEventListener("click", loadConfig);

function profileRow(profile) {
  const row = profileTemplate.content.firstElementChild.cloneNode(true);
  row.querySelector(".profile-name").textContent = profile.name;
  row.querySelector(".profile-url").textContent = profile.base_url;
  row.querySelector(".profile-model").textContent = profile.model;
  row.querySelector(".profile-key").textContent = profile.api_key || "未设置";
  row.querySelector(".edit").addEventListener("click", () => openEditor(profile));

  const message = row.querySelector(".feedback");
  const testButton = row.querySelector(".test");
  testButton.addEventListener("click", async () => {
    testButton.disabled = true;
    feedback(message, "正在查询模型列表…");
    try {
      const probe = await request(`${profilePath(profile.id)}/test`, { method: "POST" });
      if (probe.ok) {
        feedback(message, `连接成功 · ${probe.latency_ms} ms · 共 ${probe.model_count} 个模型`, "success");
      } else {
        feedback(message, probe.error, "error");
      }
    } catch (error) {
      feedback(message, `测试失败：${error.message}`, "error");
    } finally {
      testButton.disabled = false;
    }
  });

  const deleteButton = row.querySelector(".delete");
  deleteButton.addEventListener("click", async () => {
    if (!confirm(`确认删除档案「${profile.name}」？相关座位会自动解绑。`)) return;
    deleteButton.disabled = true;
    try {
      await request(profilePath(profile.id), { method: "DELETE" });
      await loadConfig();
    } catch (error) {
      feedback(message, `删除失败：${error.message}`, "error");
    } finally {
      deleteButton.disabled = false;
    }
  });
  return row;
}

function openEditor(profile) {
  form.reset();
  formError.textContent = "";
  document.querySelector("#editor-title").textContent = profile ? "编辑档案" : "新建档案";
  form.elements.id.readOnly = Boolean(profile);
  form.elements.api_key.placeholder = profile?.api_key ? `${profile.api_key} · 留空不修改` : "可选";
  if (profile) {
    for (const field of ["id", "name", "base_url", "model", "temperature", "max_tokens", "timeout_seconds"]) {
      form.elements[field].value = profile[field];
    }
  }
  dialog.showModal();
}

document.querySelector("#new-profile").addEventListener("click", () => openEditor());
document.querySelector("#cancel").addEventListener("click", () => dialog.close());
dialog.addEventListener("close", () => form.reset());

form.addEventListener("submit", async event => {
  event.preventDefault();
  formError.textContent = "";
  saveButton.disabled = true;
  const body = Object.fromEntries(new FormData(form));
  for (const field of ["temperature", "max_tokens", "timeout_seconds"]) {
    body[field] = Number(body[field]);
  }
  const editing = form.elements.id.readOnly;
  try {
    await request(editing ? profilePath(body.id) : profilesPath, { method: editing ? "PUT" : "POST", body });
    dialog.close();
    await loadConfig();
  } catch (error) {
    formError.textContent = error.message;
  } finally {
    saveButton.disabled = false;
  }
});

function seatField(binding, profiles) {
  const label = document.createElement("label");
  const select = document.createElement("select");
  label.append(`${binding.seat} 号位`, select);
  select.add(new Option("未绑定", ""));
  for (const profile of profiles) {
    select.add(new Option(`${profile.name} · ${profile.model}`, profile.id));
  }
  select.value = binding.profile_id ?? "";
  select.addEventListener("change", async () => {
    select.disabled = true;
    feedback(bindingStatus, `${binding.seat} 号位正在保存…`);
    try {
      const saved = await request(`${bindingsPath}/${binding.seat}`, {
        method: "PUT", body: { profile_id: select.value || null },
      });
      binding.profile_id = saved.profile_id;
      feedback(bindingStatus, `${binding.seat} 号位已保存`, "success");
    } catch (error) {
      select.value = binding.profile_id ?? "";
      feedback(bindingStatus, `${binding.seat} 号位保存失败：${error.message}`, "error");
    } finally {
      select.disabled = false;
    }
  });
  return label;
}
