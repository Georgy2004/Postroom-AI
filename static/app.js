"use strict";
const $ = (id) => document.getElementById(id);
const paths = {
  branch:
    "M6 8v8M6 16c0-6 12-1 12-8M9 5a3 3 0 1 1-6 0 3 3 0 1 1 6 0M9 19a3 3 0 1 1-6 0 3 3 0 1 1 6 0M21 5a3 3 0 1 1-6 0 3 3 0 1 1 6 0",
  plus: "M12 5v14M5 12h14",
  up: "M12 20V4m-7 7 7-7 7 7",
  menu: "M3 6h18M3 12h18M3 18h18",
  pen: "m14 6 4 4M5 15 16 4a2.83 2.83 0 0 1 4 4L9 19l-6 2z",
  memory: "M6 3h12a1 1 0 0 1 1 1v17l-7-4-7 4V4a1 1 0 0 1 1-1ZM9 8h6M9 12h4",
  logout: "M10 4H4v16h6m-1-8h12m-5-5 5 5-5 5",
  chart: "M3 3v17h18M8 15v-4m5 4V5m5 10V8",
  bin: "M4 6h16M9 6V3h6v3M6 6l1 15h10l1-15m-8 4v7m4-7v7",
  sliders: "M3 6h4m4 0h10M3 17h11m4 0h3M7 4v4h4V4zM14 15v4h4v-4z",
  clip: "M20 11 11 20a6 6 0 0 1-8-8l9-9a4 4 0 0 1 6 6l-9 9a2 2 0 0 1-3-3l8-8",
};
function icon(type) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("aria-hidden", "true");
  if (type === "mark") {
    const use = document.createElementNS(ns, "use");
    use.setAttribute("href", "#mark");
    svg.append(use);
  } else {
    svg.setAttribute("viewBox", "0 0 24 24");
    const path = document.createElementNS(ns, "path");
    for (const [k, v] of Object.entries({
      d: paths[type],
      fill: "none",
      stroke: "currentColor",
      "stroke-width": "1.8",
      "stroke-linejoin": "round",
      "stroke-linecap": "round",
    }))
      path.setAttribute(k, v);
    svg.append(path);
  }
  return svg;
}
document.querySelectorAll("[data-icon]").forEach((e) => e.append(icon(e.dataset.icon)));
const el = (tag, text, cls) => {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (cls) node.className = cls;
  return node;
};
const p = (text, cls) => el("p", text, cls);
const small = (text) => el("small", text);
const btn = (label, fn, cls = "border") => {
  const b = el("button", label, cls);
  b.type = "button";
  b.onclick = async () => {
    b.disabled = true;
    try {
      await fn();
    } catch (err) {
      notice(err.message);
    } finally {
      b.disabled = false;
    }
  };
  return b;
};
const prettyDate = (epoch) => (epoch ? new Date(epoch * 1000).toLocaleString() : "Never");
const root = "/api/";
let state,
  cid,
  conversation,
  register = !localStorage.getItem("postroomUsed"),
  busy = false,
  timer;
let opts = { full: false, ask: true, web: false, image: false, post_type: "", style: "" };
const modal = $("modal"),
  body = $("modalBody");
function notice(msg) {
  if (modal.open) {
    $("modalError").textContent = msg;
    $("modalError").scrollIntoView({ block: "nearest" });
    return;
  }
  $("toast").textContent = msg;
  $("toast").hidden = false;
  clearTimeout(timer);
  timer = setTimeout(() => ($("toast").hidden = true), 6000);
}
function openModal(title) {
  $("app").classList.remove("open");
  $("modalTitle").textContent = title;
  $("modalError").textContent = "";
  body.replaceChildren();
  if (!modal.open) modal.showModal();
  modal.scrollTop = 0;
}
$("close").onclick = () => modal.close();
$("hamburger").onclick = () => $("app").classList.add("open");
$("shade").onclick = () => $("app").classList.remove("open");
async function api(path, data, method = data === undefined ? "GET" : "POST") {
  const config = { method, headers: { "X-Postroom": "1", "Content-Type": "application/json" } };
  if (data !== undefined) config.body = JSON.stringify(data);
  const r = await fetch(root + path, config);
  if (r.status === 401) {
    showGate();
    throw Error("Sign in to continue.");
  }
  const result = await r.json().catch(() => ({}));
  if (!r.ok) throw Error(result.error || "Please try again.");
  return result;
}
function showGate() {
  modal.close();
  $("app").hidden = true;
  $("gate").hidden = false;
  $("welcome").textContent = register ? "Create your workspace" : "Welcome back";
  $("gateText").textContent = register
    ? "Use a local account to keep your LinkedIn drafts, chats and preferences together."
    : "Sign in to continue writing and review your activity.";
  $("submitAuth").textContent = register ? "Create account" : "Sign in";
  $("toggleAuth").textContent = register
    ? "Already have an account? Sign in"
    : "New to Postroom? Create an account";
  $("auth").elements.password.autocomplete = register ? "new-password" : "current-password";
  $("authErr").textContent = "";
}
$("toggleAuth").onclick = () => {
  register = !register;
  showGate();
};
$("auth").onsubmit = async (e) => {
  e.preventDefault();
  $("submitAuth").disabled = true;
  try {
    const fields = Object.fromEntries(new FormData(e.target));
    await api("login", { ...fields, register });
    localStorage.setItem("postroomUsed", "1");
    location.replace("/");
  } catch (err) {
    $("authErr").textContent = err.message;
  } finally {
    $("submitAuth").disabled = false;
  }
};
$("logout").onclick = async () => {
  try {
    await api("logout", {});
    sessionStorage.removeItem("current");
    location.replace("/");
  } catch (e) {
    notice(e.message);
  }
};
function activePath(suffix = "") {
  return "chats/" + cid + suffix;
}
function showSide() {
  $("username").textContent = state.name;
  $("avatar").textContent = state.name[0].toUpperCase();
  $("noteCount").textContent = state.notes.length || "";
  $("practice").hidden = state.features.writing;
  if (!state.features.writing) {
    $("introHelp").textContent =
      "Try a template, save your writing style or check activity. Enable AI writing for open-ended chat.";
    $("foot").textContent =
      "Practice mode uses simple templates. Connect services to enable more features.";
  }
  $("accountLabel").textContent = state.account
    ? state.account.expired
      ? "Reconnect"
      : state.account.name
    : "Connect LinkedIn";
  $("recent").replaceChildren();
  for (const item of state.chats) {
    const row = el("div", null, "recentRow" + (item.id === cid ? " active" : ""));
    const select = btn(
      item.title,
      async () => {
        if (busy) return;
        await reload(item.id);
      },
      "",
    );
    if (item.id === cid) $("title").textContent = item.title;
    const remove = btn(
      "",
      async () => {
        if (busy) return;
        openModal("Delete this chat?");
        body.append(
          p(
            "This deletes the conversation and its drafts from the app. Saved preferences and published LinkedIn posts are unchanged.",
          ),
          btn(
            "Delete chat",
            async () => {
              await api("chats/" + item.id, {}, "DELETE");
              modal.close();
              await reload();
            },
            "danger border",
          ),
        );
      },
      "plain",
    );
    remove.title = "Delete chat";
    remove.setAttribute("aria-label", "Delete " + item.title);
    remove.append(icon("bin"));
    row.append(select, remove);
    $("recent").append(row);
  }
}
async function reload(preferred = cid) {
  state = await api("state");
  const wanted = preferred || sessionStorage.getItem("current");
  const next = state.chats.find((c) => c.id === wanted)?.id || state.chats[0]?.id;
  if (next !== cid) {
    $("prompt").value = "";
    clearFile();
    resize();
  }
  cid = next;
  sessionStorage.setItem("current", cid);
  const loaded = await api(activePath());
  if (cid !== next) return;
  conversation = loaded;
  $("gate").hidden = true;
  $("app").hidden = false;
  $("app").classList.remove("open");
  showSide();
  renderConversation();
}
$("newChat").onclick = async () => {
  if (busy) return;
  try {
    const row = await api("chats", {});
    await reload(row.id);
    $("prompt").focus();
  } catch (e) {
    notice(e.message);
  }
};
function link(urn) {
  const a = el("a", "View on LinkedIn ↗");
  a.href = "https://www.linkedin.com/feed/update/" + urn + "/";
  a.target = "_blank";
  a.rel = "noopener noreferrer";
  return a;
}
function attachment(d) {
  const img = el("img");
  img.alt = "Suggested post illustration";
  img.src = "/api/images/" + d.draft_id;
  return img;
}
function externalLink(label, url) {
  const a = el("a", label);
  a.href = url;
  a.target = "_blank";
  a.rel = "noreferrer noopener";
  return a;
}

function projectSources(meta) {
  const group = el("details", null, "projectSources");
  group.append(
    el(
      "summary",
      meta.repo +
        " · " +
        meta.paths.length +
        " " +
        (meta.paths.length === 1 ? "file" : "files") +
        " studied",
    ),
  );
  group.append(small(meta.reader + " · " + meta.branch + " · " + meta.sha.slice(0, 10)));
  const list = el("ul");
  for (const path of meta.paths) {
    const li = el("li");
    li.append(
      meta.private
        ? document.createTextNode(path)
        : externalLink(
            path,
            "https://github.com/" +
              meta.repo +
              "/blob/" +
              meta.sha +
              "/" +
              path.split("/").map(encodeURIComponent).join("/"),
          ),
    );
    list.append(li);
  }
  group.append(list);
  if (meta.skipped.length)
    group.append(p("Skipped unreadable or filtered files · " + meta.skipped.join(", ")));
  group.append(small("Based on excerpts from the selected files. Check each claim before sharing."));
  return group;
}

function githubDialog(previous = "", direction = "") {
  if (busy) return;
  openModal("GitHub project");
  const repo = el("input");
  repo.id = "repoName";
  repo.placeholder = "https://github.com/owner/project";
  repo.value = previous;
  repo.autocomplete = "off";
  repo.maxLength = 250;
  const label = el("label", "Repository URL or owner/repo");
  label.append(repo);
  const preview = btn(
    "Preview files",
    async () => {
      if (!repo.value.trim()) throw Error("Enter a repository or choose one from your account.");
      $("modalError").textContent = "";
      preview.textContent = "Finding files…";
      try {
        const result = await api("github/preview", { repo: repo.value.trim() });
        if (modal.open && preview.isConnected) githubPreview({ ...result, direction });
      } finally {
        preview.textContent = "Preview files";
      }
    },
    "primary",
  );
  repo.onkeydown = (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      preview.click();
    }
  };
  body.append(
    p("Choose a project to turn into a LinkedIn draft. You’ll pick the files before the agent reads them."),
    label,
  );
  if (state.github) {
    const choose = btn("Browse my repositories", async () => {
      choose.textContent = "Loading repositories…";
      try {
        const rows = await api("github/repos");
        if (!rows.length) throw Error("No repositories found. Check the token’s repository access.");
        const select = el("select");
        select.setAttribute("aria-label", "Recent repositories");
        select.add(new Option("Choose a recent repository", ""));
        for (const row of rows)
          select.add(new Option(row.repo + (row.private ? " · Private" : ""), row.repo));
        select.onchange = () => {
          if (select.value) repo.value = select.value;
        };
        choose.replaceWith(select);
      } finally {
        choose.textContent = "Browse my repositories";
      }
    });
    body.append(choose, preview);
    const account = el("div", null, "ghAccount");
    account.append(
      el("b", "GitHub MCP · @" + state.github.login, "ok"),
      small("Read-only access. Disconnect removes the saved token. Existing drafts stay in your chats."),
      btn(
        "Disconnect GitHub",
        async () => {
          await api("github/disconnect", {});
          state.github = null;
          if (modal.open) githubDialog(repo.value, direction);
        },
        "border danger",
      ),
    );
    body.append(account);
  } else {
    body.append(preview, small("Public repositories work without a GitHub account."));
    const section = el("div", null, "ghAccount");
    const token = el("input");
    token.type = "password";
    token.autocomplete = "off";
    token.placeholder = "github_pat_…";
    token.maxLength = 260;
    token.spellcheck = false;
    const tokenLabel = el("label", "Fine-grained personal access token");
    tokenLabel.append(token);
    const connect = btn("Connect GitHub MCP", async () => {
      if (!token.value.trim()) throw Error("Enter a fine-grained token to connect your account.");
      connect.textContent = "Connecting…";
      $("modalError").textContent = "";
      try {
        state.github = await api("github/connect", { token: token.value.trim() });
        if (modal.open && connect.isConnected) githubDialog(repo.value, direction);
      } finally {
        token.value = "";
        connect.textContent = "Connect GitHub MCP";
      }
    });
    section.append(
      el("h3", "Connect for private repositories"),
      p("Choose only the repositories you need and give Contents read-only access."),
      externalLink("Create a token on GitHub ↗", "https://github.com/settings/personal-access-tokens/new"),
      tokenLabel,
      small("Postroom encrypts your token locally. Keep it out of chat."),
      connect,
    );
    body.append(section);
  }
  repo.focus();
}
function githubPreview(info) {
  openModal("Choose project files");
  const summary = el("div", null, "repoSummary");
  summary.append(
    el("strong", info.repo),
    small(
      [info.private ? "Private" : "Public", info.language, info.branch, info.sha.slice(0, 8)]
        .filter(Boolean)
        .join(" · "),
    ),
    btn("Change project", () => githubDialog(info.repo, angle.value), "link"),
  );
  const angle = el("textarea");
  angle.rows = 2;
  angle.maxLength = 8000;
  angle.placeholder = "For example, explain the problem I solved and how the app works.";
  angle.value = info.direction || "";
  const field = el("label", "What should the post focus on? (optional)");
  field.append(angle);
  const count = el("label");
  const fileList = el("div", null, "repoFiles");
  const selected = [];
  for (const path of info.choices) {
    const item = el("label", null, "check");
    const c = el("input");
    c.type = "checkbox";
    c.value = path;
    c.checked = info.suggested.includes(path);
    c.onchange = () => {
      if (permission) permission.checked = false;
      update();
    };
    selected.push(c);
    item.append(c, el("span", path));
    fileList.append(item);
  }
  body.append(summary, field, count, fileList);
  if (info.partial || info.choices.length >= 100)
    body.append(small("Showing a selection of supported files from a large project."));
  body.append(
    small(
      state.features.writing
        ? "The writing service receives filtered excerpts from the selected files. This uses full review, with web search and images off."
        : "Practice mode uses local rules to summarize documentation, imports and file types. Enable AI writing for deeper analysis.",
    ),
  );
  if (info.private)
    body.append(
      p(
        "Select only files you have permission to share. Filtering can miss secrets. The chat saves the repository name, file paths, findings and drafts.",
        "warn",
      ),
    );
  const permission = info.private
    ? check(
        state.features.writing
          ? "I authorize sending these private excerpts to the writing service."
          : "I authorize reading these private files for a local draft.",
        false,
      )
    : null;
  const include = info.private ? null : check("Include the GitHub link in the draft", true);
  const build = btn(
    "Create project draft",
    async () => {
      if (busy) return;
      const github = {
        repo: info.repo,
        sha: info.sha,
        binding: info.binding,
        private: info.private,
        paths: selected.filter((c) => c.checked).map((c) => c.value),
        consent: !!permission?.checked,
        include_link: !!include?.checked,
      };
      const text =
        "Draft a LinkedIn post about the selected GitHub project." +
        (angle.value.trim() ? " " + angle.value.trim() : "");
      busy = true;
      resize();
      $("modalError").textContent = "";
      build.textContent = "Reading files and drafting…";
      for (const field of body.querySelectorAll("input,button,textarea")) field.disabled = true;
      try {
        await api(activePath("/messages"), {
          text,
          github,
          options: { ...opts, web: false, image: false },
        });
        if (modal.open && build.isConnected) modal.close();
        opts.web = opts.image = false;
        await reload();
      } finally {
        busy = false;
        resize();
        if (build.isConnected) {
          for (const field of body.querySelectorAll("input,button,textarea")) field.disabled = false;
          build.textContent = "Create project draft";
          update();
        }
      }
    },
    "primary",
  );
  function update() {
    const n = selected.filter((c) => c.checked).length;
    count.textContent = "Files to study · " + n + " / " + info.limit;
    for (const c of selected) c.disabled = !c.checked && n >= info.limit;
    build.disabled = !n || n > info.limit || (permission && !permission.checked);
  }
  if (permission) permission.onchange = update;
  body.append(build);
  update();
  modal.scrollTop = 0;
}
$("github").onclick = $("githubAttach").onclick = () => githubDialog();
modal.addEventListener("close", () => {
  body.replaceChildren();
});

function draftCard(d) {
  const card = el("section", null, "draft"),
    details = d.details || {};
  const meta = el("div", null, "meta");
  meta.append(
    el("span", details.mode + (details.score != null ? " · " + details.score + "/10" : "")),
    el("span", [...d.body].length + " / 3,000"),
  );
  card.append(meta, el("div", d.body, "posttext"));
  if (d.has_image) {
    const image = attachment(d);
    const a = el("a", "Download image");
    a.href = image.src;
    a.download = "post-image";
    card.append(image, a);
  }
  if (details.github) {
    card.append(projectSources(details.github));
    if (details.github.private)
      card.append(p("Private repository · Check for confidential details before sharing.", "warn"));
  }
  if (details.warnings?.length) card.append(p(details.warnings.join(" · "), "warn"));
  const current = conversation.active === d.draft_id && d.status === "draft";
  if (details.alternatives?.length || details.facts?.length) {
    const extra = el("details");
    extra.append(el("summary", "Other versions & source facts"));
    for (const alt of details.alternatives || []) {
      extra.append(el("h3", alt.title), p(alt.text));
      if (current) extra.append(btn("Use this version", () => editDraft(d, alt.text), "link"));
    }
    if (details.facts?.length) extra.append(el("h3", "Source facts"));
    for (const fact of details.facts || []) extra.append(p("• " + fact.text + " (" + fact.source + ")"));
    card.append(extra);
  }
  const actions = el("div", null, "actions");
  actions.append(
    btn("Copy", async () => {
      await navigator.clipboard.writeText(d.body);
      notice("Copied.");
    }),
    btn("Download", () => {
      const a = el("a");
      a.href = URL.createObjectURL(new Blob([d.body], { type: "text/plain" }));
      a.download = "linkedin-post.txt";
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 5000);
    }),
  );
  if (current) {
    actions.append(btn("Edit", () => editDraft(d, d.body)));
    const review = btn("Review & publish", () => reviewDraft(d), "primary");
    review.disabled = [...d.body].length > 3000;
    actions.append(review);
  } else if (d.status === "published") actions.append(link(d.urn));
  else if (d.status === "sending" || d.status === "unknown")
    card.append(p("Check LinkedIn for delivery. This draft cannot be sent again automatically.", "warn"));
  else actions.append(small("Earlier version"));
  card.append(actions);
  return card;
}
function turn(row) {
  const div = el("div", null, "turn " + row.role),
    area = el("div", null, row.role === "assistant" ? "answer" : "text");
  if (row.role === "assistant") {
    div.append(icon("mark"));
    area.append(el("div", row.text, "text"));
    if (row.body) area.append(draftCard(row));
  } else {
    area.textContent = row.text;
    if (row.has_attachment) {
      const img = el("img", null, "user-attachment");
      img.src = "/api/attachments/" + row.id;
      img.alt = "Attached screenshot";
      area.append(img);
    }
    if (row.id) {
      const edit = btn("Edit", async () => {
        if (busy) return;
        openModal("Edit and resend (new chat branch)");
        const box = el("textarea"); box.rows = 5; box.value = row.text;
        body.append(box, small("The original chat and published posts are preserved."), btn("Send", async () => {
          if (busy || !box.value.trim()) return;
          busy = true; resize();
          try {
            const payload = {text:box.value, edit_mid:row.id, options:opts};
            if (row.has_attachment) {
              const response = await fetch("/api/attachments/"+row.id);
              if (!response.ok) throw Error("Attachment unavailable");
              const blob = await response.blob();
              payload.image_mime = blob.type; payload.image_data = await encodeImage(blob);
            }
            const result = await api(activePath("/messages"),payload);
            modal.close(); await reload(result.cid);
          } finally { busy = false; resize(); }
        }, "primary"));
      }, "plain");
      edit.classList.add("edit-query"); area.append(edit);
    }
  }
  div.append(area);
  $("messages").append(div);
}
function scrollDown() {
  requestAnimationFrame(() => ($("scroll").scrollTop = $("scroll").scrollHeight));
}
function renderConversation() {
  $("messages").replaceChildren();
  $("intro").hidden = !!conversation.messages.length;
  conversation.messages.forEach(turn);
  $("prompt").placeholder = conversation.pending
    ? "Add the missing details, or type skip…"
    : "Ask a question or describe your post…";
  scrollDown();
}
function editDraft(d, text) {
  openModal("Edit draft");
  const box = el("textarea");
  box.rows = 12;
  box.value = text;
  box.setAttribute("aria-label", "Draft text");
  const count = small("");
  const save = btn(
    "Save changes",
    async () => {
      await api(activePath("/edit"), { draft_id: d.draft_id, text: box.value });
      modal.close();
      await reload();
    },
    "primary",
  );
  box.oninput = () => {
    const size = [...box.value].length;
    count.textContent = size + " / 3,000";
    save.disabled = size > 3000 || !box.value.trim();
  };
  box.oninput();
  body.append(box, count, save);
}
function check(label, value, disabled = false) {
  const wrap = el("label", null, "check"),
    input = el("input");
  input.type = "checkbox";
  input.checked = value;
  input.disabled = disabled;
  wrap.append(input, document.createTextNode(label));
  body.append(wrap);
  return input;
}
function reviewDraft(d) {
  const a = state.account;
  if (!a || a.expired || !a.write) {
    connectionDialog();
    return;
  }
  openModal("Review public post");
  if (d.details?.github?.private)
    body.append(
      p("Based on private files. Confirm that every detail below is approved for public sharing.", "warn"),
    );
  body.append(el("h3", a.name + " · Public"), el("div", d.body, "posttext"));
  let include = null;
  if (d.has_image) {
    body.append(attachment(d));
    include = check("Include this image", true);
  }
  body.append(
    p(
      "This will publish to your personal LinkedIn feed. It does not create a job listing or a native poll.",
      "warn",
    ),
  );
  const confirm = check("I approve this exact public post.", false);
  const send = btn(
    "Publish on LinkedIn",
    async () => {
      if (!confirm.checked) return;
      confirm.disabled = true;
      if (include) include.disabled = true;
      try {
        await api(activePath("/publish"), {
          binding: a.binding,
          draft_id: d.draft_id,
          with_image: include?.checked || false,
          confirm_public: true,
        });
        modal.close();
        notice("Published on LinkedIn.");
      } catch (err) {
        modal.close();
        notice(err.message);
      } finally {
        await reload();
      }
    },
    "primary",
  );
  send.disabled = true;
  confirm.onchange = () => (send.disabled = !confirm.checked);
  if (include)
    include.onchange = () => {
      confirm.checked = false;
      send.disabled = true;
    };
  body.append(send);
}
function memoryDialog() {
  openModal("Memory");
  body.append(
    p(
      "I use the last 12 chat messages and the current draft in this chat. The notes below also guide future chats. Leave out passwords and private details.",
    ),
  );
  const box = el("textarea");
  box.rows = 2;
  box.maxLength = 300;
  box.placeholder = "I prefer short posts without hashtags.";
  box.setAttribute("aria-label", "New saved note");
  body.append(
    box,
    btn(
      "Save note",
      async () => {
        await api("notes", { note: box.value });
        state = await api("state");
        showSide();
        memoryDialog();
      },
      "primary",
    ),
  );
  if (!state.notes.length) body.append(small("No saved notes yet."));
  for (const note of state.notes) {
    const panel = el("div", null, "panel");
    panel.append(
      el("div", note.note),
      btn(
        "Forget note",
        async () => {
          await api("notes/" + note.id, {}, "DELETE");
          state = await api("state");
          showSide();
          memoryDialog();
        },
        "plain danger",
      ),
    );
    body.append(panel);
  }
  body.append(small("Forgetting a note keeps earlier messages. Delete a chat to remove its history."));
}
$("memory").onclick = memoryDialog;
function connectionDialog() {
  openModal("LinkedIn connection");
  const a = state.account;
  if (a) {
    body.append(
      el("h3", a.name),
      p(
        a.expired
          ? "Your sign-in expired. Reconnect to continue."
          : "Access expires " + prettyDate(a.expires),
      ),
      p(
        "Publishing · " +
          (a.write ? "Allowed" : "Unavailable") +
          "\nEngagement · " +
          (a.stats ? "Allowed" : "Extra approval required") +
          "\nSeparate likes · " +
          (a.likes ? "Allowed" : "Extra approval required"),
        "posttext",
      ),
    );
  } else {
    body.append(
      p(
        "Connect a personal profile to publish reviewed posts. Sign in on LinkedIn and choose whether to grant access. Your LinkedIn password stays with LinkedIn.",
      ),
    );
  }
  if (state.features.linkedin) {
    body.append(
      btn(
        a ? "Reconnect LinkedIn" : "Continue to LinkedIn",
        async () => {
          const out = await api("linkedin/connect", {});
          location.assign(out.url);
        },
        "primary",
      ),
    );
  } else
    body.append(
      p(
        "LinkedIn credentials haven’t been configured. Follow the setup guide to register a callback and add the app credentials. You can still save and download drafts.",
        "warn",
      ),
    );
  if (a)
    body.append(
      btn(
        "Disconnect",
        async () => {
          await api("linkedin/disconnect", {});
          modal.close();
          await reload();
          notice("Connection removed. Monitoring stopped.");
        },
        "border danger",
      ),
      small(
        "Disconnect removes this app’s local token and stops checks. To revoke authorization, use LinkedIn settings.",
      ),
    );
  body.append(small("Local account ID for recruiter setup · " + state.uid));
}
$("connect").onclick = connectionDialog;
async function activityDialog() {
  state = await api("state");
  showSide();
  openModal("Activity");
  const a = state.account;
  body.append(el("h3", "LinkedIn posts"));
  if (!a || !a.stats || a.expired) {
    body.append(
      p(
        a
          ? "Engagement checks require a valid connection and approved read permissions."
          : "Connect a profile with member analytics access to check engagement.",
      ),
      btn(a ? "Connection details" : "Connect LinkedIn", connectionDialog),
    );
  } else {
    const monitor = check(
      "Check " +
        (a.aggregate ? "member totals and " : "") +
        "the latest 10 tracked posts every " +
        state.minutes +
        " minutes",
      !!a.monitoring,
    );
    monitor.onchange = async () => {
      try {
        await api("linkedin/monitor", { enabled: monitor.checked });
        await activityDialog();
      } catch (e) {
        monitor.checked = !monitor.checked;
        notice(e.message);
      }
    };
    body.append(
      small(
        "Checks run while the server is on. Last background or batch check · " + prettyDate(a.last_poll),
      ),
    );
    if (a.error) body.append(p(a.error, "warn"));
    if (state.totals && a.aggregate) {
      const t = state.totals;
      const total = el("div", null, "panel");
      total.append(
        el("b", "All member posts"),
        p(t.metrics.reactions + " reactions · " + t.metrics.comments + " comments"),
        small("Last successful check · " + prettyDate(t.checked)),
        small("Analytics may lag behind LinkedIn. Reactions include likes."),
      );
      body.append(total);
    }
    if (state.posts.length || a.aggregate)
      body.append(
        btn(
          "Refresh activity",
          async () => {
            await api("linkedin/refresh", {});
            await activityDialog();
          },
          "primary",
        ),
      );
    body.append(
      small(
        "Publish here to start tracking. With member analytics, add an older post by typing /track followed by a share or ugcPost URN in chat.",
      ),
    );
  }
  for (const item of state.posts) {
    const card = el("div", null, "panel");
    card.append(el("b", item.title), link(item.urn));
    if (item.error) card.append(p(item.error, "warn"));
    if (item.metrics) {
      const values = Object.entries(item.metrics).map(([k, v]) => {
        const prev = item.previous?.[k],
          delta = prev == null ? 0 : v - prev;
        return v + " " + k + (delta ? " (" + (delta > 0 ? "+" : "") + delta + ")" : "");
      });
      card.append(p(values.join(" · ")), small("Last successful check · " + prettyDate(item.checked)));
      if (item.metrics.likes == null)
        card.append(small("Reactions include likes. Separate likes unavailable."));
    } else card.append(small("No saved counts."));
    card.append(
      btn(
        "Stop tracking",
        async () => {
          await api("linkedin/posts/" + encodeURIComponent(item.urn), {}, "DELETE");
          await activityDialog();
        },
        "plain",
      ),
    );
    body.append(card);
  }
  body.append(el("h3", "Job applications"));
  if (!state.jobs.length)
    body.append(
      p(
        "No jobs assigned. An approved Apply Connect integration is required. Posting a hiring update alone does not enable applicant counts.",
      ),
    );
  for (const job of state.jobs) {
    const panel = el("div", null, "panel");
    panel.append(
      el("b", job.title),
      p(job.total + " unique applications received since tracking began"),
      small("Last event · " + prettyDate(job.last_received)),
    );
    body.append(panel);
  }
}
$("activity").onclick = () => activityDialog().catch((e) => notice(e.message));
$("settings").onclick = () => {
  openModal("Draft options");
  const f = state.features;
  if (!f.writing) {
    body.append(
      p(
        "Practice mode uses local templates. Configure the writing service in .env and restart the app for AI chat, research and the full three-draft workflow.",
      ),
    );
    return;
  }
  body.append(
    p("These options apply to drafts in this tab. Switch off full review for a quicker single draft."),
  );
  const full = check("Full review with three versions", opts.full);
  const ask = check("Ask for missing details", opts.ask);
  const web = check(
    "Search the web for this topic" + (!f.search ? " · Setup required" : ""),
    opts.web,
    !f.search,
  );
  const image = check("Suggest an image" + (!f.image ? " · Setup required" : ""), opts.image, !f.image);
  const type = el("select");
  type.add(new Option("Auto-detect", ""));
  for (const key of state.post_types) type.add(new Option(key.replaceAll("_", " "), key));
  type.value = opts.post_type;
  const style = el("textarea");
  style.value = opts.style;
  style.maxLength = 350;
  style.placeholder = "Friendly, fewer than 150 words";
  const label = el("label", "Post type"),
    label2 = el("label", "Style for this session");
  label.append(type);
  label2.append(style);
  body.append(
    label,
    label2,
    small(
      "Attachments, images and web search use full review. Research shares search queries with an external service. Attachments take the place of web search.",
    ),
    btn(
      "Save options",
      () => {
        opts = {
          full: full.checked || web.checked || image.checked,
          ask: ask.checked,
          web: web.checked,
          image: image.checked,
          post_type: type.value,
          style: style.value,
        };
        $("modeName").textContent = opts.full ? "Full review" : "Quick draft";
        modal.close();
      },
      "primary",
    ),
  );
};
const promptBox = $("prompt");
let selectedFile = null, previewUrl = null;
const imageTypes = ["image/png","image/jpeg","image/webp"];
function encodeImage(file) {
  return new Promise((resolve,reject)=>{const r=new FileReader();r.onload=()=>resolve(r.result.split(",")[1]);r.onerror=reject;r.readAsDataURL(file);});
}
function selectFile(f) {
  clearFile();
  if (!f) return;
  const image = imageTypes.includes(f.type);
  if (f.size > (image ? 5*1024*1024 : 600000)) {notice("Attachment too large.");return;}
  selectedFile=f;
  $("fileName").textContent=f.name || "Screenshot";
  if (image) {previewUrl=URL.createObjectURL(f); $("imagePreview").src=previewUrl; $("imagePreview").hidden=false;}
  $("attached").hidden=false; resize();
}
promptBox.addEventListener("paste", e=>{
  const item=Array.from(e.clipboardData?.items || []).find(i=>imageTypes.includes(i.type));
  if(item){e.preventDefault();selectFile(item.getAsFile());}
});
function resize() {
  promptBox.rows = Math.min(
    7,
    Math.max(
      2,
      promptBox.value.split("\n").reduce((n, t) => n + Math.max(1, Math.ceil(t.length / 78)), 0),
    ),
  );
  $("send").disabled = busy || (!promptBox.value.trim() && !selectedFile);
}
function clearFile() {
  selectedFile = null;
  if (previewUrl) URL.revokeObjectURL(previewUrl);
  previewUrl=null; $("imagePreview").hidden=true; $("imagePreview").removeAttribute("src");
  $("file").value = "";
  $("attached").hidden = true;
  resize();
}
$("remove").onclick = clearFile;
$("attach").onclick = () => {
  if (!state.features.writing) {
    notice("Enable AI writing before adding a source file.");
    return;
  }
  $("file").click();
};
$("file").onchange = () => selectFile($("file").files[0]);
document.querySelectorAll("[data-prompt]").forEach(
  (b) =>
    (b.onclick = () => {
      promptBox.value = b.dataset.prompt;
      resize();
      promptBox.focus();
    }),
);
async function send() {
  const text = promptBox.value.trim() || (selectedFile ? "Explain this attachment." : "");
  if (!text || busy) return;
  if (/(?:github_pat_|gh[pousr]_)[a-z0-9_]{12,}/i.test(text)) {
    promptBox.value = "";
    resize();
    notice("Keep your token private. Use Connect GitHub MCP in the GitHub panel.");
    return;
  }
  busy = true;
  promptBox.value = "";
  resize();
  $("intro").hidden = true;
  turn({ role: "user", text });
  turn({ role: "assistant", text: "Working on it…" });
  scrollDown();
  const file = selectedFile;
  const isImage = file && imageTypes.includes(file.type);
  try {
    const result = await api(activePath("/messages"), {
      text,
      options: opts,
      source: file && !isImage ? await file.text() : "",
      image_data: isImage ? await encodeImage(file) : "",
      image_mime: isImage ? file.type : "",
      filename: file?.name || "",
    });
    if (result.github_preview) {
      renderConversation();
      busy = false;
      if (result.github_preview.repo) githubPreview(result.github_preview);
      else githubDialog("", result.github_preview.direction);
      return;
    }
    clearFile();
    opts.web = false;
    opts.image = false;
    await reload();
  } catch (err) {
    renderConversation();
    if (!promptBox.value) promptBox.value = text;
    notice(err.message);
  } finally {
    busy = false;
    resize();
    if (!modal.open) promptBox.focus();
  }
}
$("send").onclick = send;
promptBox.oninput = resize;
promptBox.onkeydown = (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    send();
  }
};
(async () => {
  try {
    await reload();
    const status = new URLSearchParams(location.search).get("linkedin");
    if (status) {
      history.replaceState(null, "", "/");
      notice(
        status === "connected"
          ? "LinkedIn connected."
          : "Connection was cancelled or failed. Check the callback address, requested permissions and app credentials.",
      );
    }
  } catch (e) {
    if ($("gate").hidden) notice(e.message);
  }
})();
