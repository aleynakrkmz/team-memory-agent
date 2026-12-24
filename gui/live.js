/* Live Mode. Replay Mode stays in the page script and does not call this file. */
(() => {
  const FOOT = document.getElementById("foot").textContent;
  const OFFLINE = [
    "Live Mode needs the local server. Replay Mode on this page does not.",
    "",
    "uv run python -m app.web --db data/live/memory.sqlite --port 8000",
    "",
    "Then open http://127.0.0.1:8000 and choose Live Mode.",
    "Speech-to-text is optional. Without faster-whisper you can still type the transcript.",
    "Install it with: uv pip install faster-whisper",
  ].join("\n");

  let health = null;
  let session = null;
  let proposals = { proposals: [] };
  let traceLines = [];
  let shownMeeting = null;
  let listening = null;
  // Speaker tracks waiting to be transcribed: { key, file, url, speaker, guessed, seconds }
  let pendingTracks = [];
  let tracksBusy = false;
  // Text in the paste box that has not been added yet; kept across page updates.
  let transcriptDraft = "";
  // The projects saved next to this one: { current, projects: [{ name, project_id, meeting_no }] }
  let projects = { current: null, projects: [] };
  // Read-only outputs (design §3), computed by the server from the approved list.
  let load = null;
  let notes = null;
  // The meeting whose notes are shown; null follows the current meeting.
  let notesMeeting = null;
  let ownerAnswer = null;
  const TRACK_TYPES = [".wav", ".mp3", ".m4a"];

  const $ = (id) => document.getElementById(id);

  function esc(value) {
    return String(value ?? "").replace(/[&<>"']/g, (ch) => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;",
    }[ch]));
  }

  function today() {
    const now = new Date();
    const month = String(now.getMonth() + 1).padStart(2, "0");
    const day = String(now.getDate()).padStart(2, "0");
    return `${now.getFullYear()}-${month}-${day}`;
  }

  function weekLater(day) {
    const next = new Date(day + "T00:00:00Z");
    next.setUTCDate(next.getUTCDate() + 7);
    return next.toISOString().slice(0, 10);
  }

  async function api(path, options) {
    const response = await fetch(path, options);
    const text = await response.text();
    let body = null;
    try {
      body = text ? JSON.parse(text) : null;
    } catch {
      body = { message: text };
    }
    if (!response.ok) {
      const error = new Error((body && body.message) || response.statusText);
      error.status = response.status;
      throw error;
    }
    return body;
  }

  function setMode(mode) {
    document.body.dataset.mode = mode;
    $("replay").hidden = mode !== "replay";
    $("live").hidden = mode !== "live";
    $("mode-replay").classList.toggle("on", mode === "replay");
    $("mode-live").classList.toggle("on", mode === "live");
    $("mode-replay").setAttribute("aria-selected", mode === "replay" ? "true" : "false");
    $("mode-live").setAttribute("aria-selected", mode === "live" ? "true" : "false");
    $("foot").textContent = mode === "live"
      ? "Live Mode uses the local server and the project SQLite database. Replay Mode stays on this page."
      : FOOT;
    if (mode === "live") enterLive();
  }
  window.setMode = setMode;

  function showOffline() {
    health = null;
    $("live-status").innerHTML = '<span class="pill bad">Server offline</span>';
    $("live-root").innerHTML = `<div class="panel"><h2>Start the server</h2><p>Replay Mode keeps working with no backend. Live Mode talks to a local Python server.</p><pre class="cmd">${esc(OFFLINE)}</pre></div>`;
  }

  async function enterLive() {
    $("live-root").innerHTML = '<p class="meta">Checking the local server…</p>';
    try {
      health = await api("/api/health");
    } catch {
      showOffline();
      return;
    }
    try {
      await refreshAll();
    } catch (error) {
      $("live-root").innerHTML = `<div class="warn">${esc(error.message)}</div>`;
    }
  }

  async function refreshAll() {
    const next = await api("/api/session");
    if (next.meeting_no !== shownMeeting) {
      traceLines = [];
      shownMeeting = next.meeting_no;
      notesMeeting = null;
    }
    session = next;
    try {
      projects = await api("/api/projects");
    } catch {
      projects = { current: null, projects: [] }; // a server started before this page has no project list
    }
    proposals = session.ready ? await api("/api/proposals") : { proposals: [] };
    await refreshOutputs();
    render();
    if (session.run && session.run.status === "running") {
      if (listening !== session.run.run_id) traceLines = [];
      listen(session.run.run_id);
    }
    else if (session.run && traceLines.length === 0) {
      try {
        const full = await api("/api/runs/" + encodeURIComponent(session.run.run_id));
        traceLines = (full.events || []).map(describe);
        paintTrace();
      } catch {
        /* The run record can exist before its trace file does. */
      }
    }
  }

  function pill(ok, text) {
    return `<span class="pill ${ok ? "" : "bad"}">${esc(text)}</span>`;
  }

  function statusPills() {
    if (!health) {
      $("live-status").innerHTML = '<span class="pill bad">Server offline</span>';
      return;
    }
    const ollama = health.ollama || {};
    const whisper = health.whisper || {};
    $("live-status").innerHTML = [
      pill(ollama.available, ollama.available ? `Ollama · ${ollama.model}` : "Ollama offline"),
      pill(whisper.available, whisper.available ? "Whisper ready" : "Whisper unavailable"),
    ].join("");
  }

  function speakerOptions(selected) {
    const members = (session && session.members) || [];
    const names = members.map((member) => member.name);
    const extra = selected && !names.includes(selected)
      ? `<option value="${esc(selected)}" selected>${esc(selected)}</option>`
      : "";
    return extra + members.map((member) => {
      const on = member.name === selected ? " selected" : "";
      return `<option value="${esc(member.name)}"${on}>${esc(member.name)}</option>`;
    }).join("");
  }

  function memberRow(name, role, aliases) {
    return `<div class="tools member"><input class="m-name grow" placeholder="Name" value="${esc(name)}"><input class="m-role grow" placeholder="Role" value="${esc(role)}"><input class="m-alias grow" placeholder="Aliases, comma separated" value="${esc(aliases)}"><button type="button" class="m-remove">Remove</button></div>`;
  }

  function render() {
    statusPills();
    const root = $("live-root");
    if (!session || !session.ready) {
      root.innerHTML = projectsHtml() + setupHtml();
      bindSetup();
      bindProjects();
      return;
    }
    root.innerHTML = projectsHtml() + liveHtml();
    paintTrace();
    bindLive();
    bindOutputs();
    bindProjects();
  }

  function projectsHtml() {
    const saved = projects.projects;
    const isNew = !saved.some((item) => item.name === projects.current);
    if (isNew && !saved.length) return "";
    const running = session.run && session.run.status === "running";
    const off = running ? "disabled" : "";
    const options = (isNew ? '<option value="" selected>New project</option>' : "") + saved.map((item) => `<option value="${esc(item.name)}"${item.name === projects.current ? " selected" : ""}>${esc(item.project_id)} · meeting ${item.meeting_no}</option>`).join("");
    return `<div class="tools" id="project-bar"><label class="meta" for="project-pick">Project</label><select id="project-pick" ${off}>${options}</select>${isNew ? "" : `<button type="button" id="project-new" ${off}>New project</button>`}</div>`;
  }

  async function openProject(name) {
    try {
      await api("/api/projects/open", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name }),
      });
    } catch (error) {
      fail(error);
      return;
    }
    clearTracks();
    transcriptDraft = "";
    ownerAnswer = null;
    notesMeeting = null;
    traceLines = [];
    shownMeeting = null;
    await refreshAll();
    window.scrollTo(0, 0);
  }

  function bindProjects() {
    const pick = $("project-pick");
    if (pick) pick.onchange = () => { if (pick.value) openProject(pick.value); };
    const fresh = $("project-new");
    if (fresh) fresh.onclick = () => openProject(null);
  }

  function setupHtml() {
    return `<form class="panel" id="setup-form"><h2>Session setup</h2><p class="meta">Name the project and the team. The coordinator is the only person who can approve proposals.</p><p class="meta">${esc((health.ollama && health.ollama.message) || "")}</p><p class="meta">${esc((health.whisper && health.whisper.message) || "")}</p><div id="live-error" class="warn" hidden></div><div class="tools"><input id="project-id" class="grow" placeholder="Project id" required><input id="coordinator" class="grow" placeholder="Coordinator" required><input id="meeting-date" type="date" value="${today()}" required></div><div id="member-rows" class="stack" style="margin-top:12px">${memberRow("", "", "")}${memberRow("", "", "")}</div><div class="tools" style="margin-top:12px"><button type="button" id="add-member">Add member</button><button type="submit" class="primary">Save team</button></div></form>`;
  }

  function bindSetup() {
    $("add-member").onclick = () => {
      $("member-rows").insertAdjacentHTML("beforeend", memberRow("", "", ""));
      bindRemove();
    };
    bindRemove();
    $("setup-form").onsubmit = async (event) => {
      event.preventDefault();
      const members = [...document.querySelectorAll("#member-rows .member")].map((row) => ({
        name: row.querySelector(".m-name").value.trim(),
        role: row.querySelector(".m-role").value.trim(),
        aliases: row.querySelector(".m-alias").value.split(",").map((part) => part.trim()).filter(Boolean),
      })).filter((member) => member.name || member.role);
      try {
        await api("/api/session", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            project_id: $("project-id").value.trim(),
            coordinator: $("coordinator").value.trim(),
            meeting_date: $("meeting-date").value,
            members,
          }),
        });
        await refreshAll();
      } catch (error) {
        const box = $("live-error");
        box.hidden = false;
        box.textContent = error.message;
      }
    };
  }

  function bindRemove() {
    document.querySelectorAll(".m-remove").forEach((button) => {
      button.onclick = () => {
        const rows = document.querySelectorAll("#member-rows .member");
        if (rows.length === 1) return;
        button.closest(".member").remove();
      };
    });
  }

  async function refreshOutputs() {
    load = null;
    notes = null;
    if (!session || !session.ready) {
      ownerAnswer = null;
      return;
    }
    try {
      load = await api("/api/workload");
    } catch {
      load = null;
    }
    const meeting = notesTarget();
    if (meeting !== null) {
      try {
        notes = await api("/api/notes?meeting=" + meeting);
      } catch {
        notes = null;
      }
    }
  }

  // Meetings that have notes: the saved ones (a meeting is saved when its run starts).
  function savedMeetings() {
    return (session.meetings || []).filter((meeting) => meeting.locked);
  }

  // The chosen meeting if it is saved; else the current meeting if saved; else the last saved one.
  function notesTarget() {
    const saved = savedMeetings().map((meeting) => meeting.meeting_no);
    if (!saved.length) return null;
    if (notesMeeting !== null && saved.includes(notesMeeting)) return notesMeeting;
    if (saved.includes(session.meeting_no)) return session.meeting_no;
    return saved[saved.length - 1];
  }

  function liveHtml() {
    const locked = session.locked;
    const running = session.run && session.run.status === "running";
    const done = session.run && session.run.status === "completed";
    const names = session.members.map((member) => member.name).join(", ");
    const meeting = String(session.meeting_no).padStart(2, "0");
    return `
      <p class="meta" id="live-error"></p>
      <section class="panel">
        <h2>Meeting ${meeting}</h2>
        <p>${esc(session.project_id)} · coordinator ${esc(session.coordinator)} · ${esc(names)}</p>
        <p class="meta">${esc(session.meeting_date)} · ${locked ? "Saved in SQLite" : "Draft, not saved until you run the agent"} · ${session.tasks.length} task${session.tasks.length === 1 ? "" : "s"}</p>
        <p class="meta">${esc(health.ollama.message || "")}</p>
        <p class="meta">${esc(health.whisper.message || "")}</p>
      </section>
      <section class="panel">
        <h2>Audio</h2>
        <div class="stack">
          <form id="clip-form" class="tools">
            <input id="clip-file" type="file" accept=".wav,.mp3,.webm,.m4a,.ogg,audio/*" ${locked ? "disabled" : ""}>
            <select id="clip-speaker" aria-label="Upload speaker">${speakerOptions(session.members[0] && session.members[0].name)}</select>
            <button type="submit" ${locked ? "disabled" : ""}>Upload one file</button>
          </form>
          <form id="track-form" class="stack">
            <div id="track-zone" class="drop${locked ? " off" : ""}" tabindex="${locked ? "-1" : "0"}" role="button" aria-label="Add speaker recordings: drop files here or press Enter to choose files">
              <b>Drop one recording per speaker here</b>
              <span class="meta">or <span class="link-like">choose files</span> · .wav, .mp3 or .m4a</span>
              <span class="meta">Use the recordings of one meeting, all started at the same moment (for example a per-participant export from Zoom, Teams or Meet). The speaker is the file name when it matches a team member; otherwise choose it below.</span>
              <input id="track-files" type="file" accept=".wav,.mp3,.m4a,audio/wav,audio/mpeg,audio/mp4,audio/x-m4a" multiple hidden ${locked ? "disabled" : ""}>
            </div>
            <div id="track-list"></div>
          </form>
        </div>
        <h2 style="margin-top:18px">Recordings</h2>
        ${session.recordings.length ? session.recordings.map(recordingHtml).join("") : '<p class="meta">No audio stored yet.</p>'}
      </section>
      <section class="panel">
        <h2>Transcript</h2>
        <p class="meta">Lines are Speaker: text. Edit them before you run the agent. After the run, SQLite keeps this transcript as it was.</p>
        <div id="lines">${session.lines.map(lineHtml).join("") || '<p class="meta">No lines yet.</p>'}</div>
        <form id="line-form" class="tools" style="margin-top:12px">
          <select id="new-speaker" ${locked ? "disabled" : ""}>${speakerOptions(session.coordinator)}</select>
          <input id="new-text" class="grow" placeholder="Add a line" ${locked ? "disabled" : ""}>
          <button type="submit" class="primary" ${locked ? "disabled" : ""}>Add line</button>
        </form>
        ${locked ? "" : importHtml()}
      </section>
      <section class="panel">
        <h2>Run agent</h2>
        <div class="tools">
          <select id="system" aria-label="System">
            <option value="agent">Agent</option>
            <option value="b1">B1</option>
            <option value="b2">B2</option>
          </select>
          <button type="button" id="run-agent" class="primary" ${running || done || !session.lines.length ? "disabled" : ""}>${running ? "Running…" : "Run agent"}</button>
          ${done ? '<button type="button" id="next-meeting">Next meeting</button><input id="next-date" type="date" value="' + esc(weekLater(session.meeting_date)) + '">' : ""}
        </div>
        ${session.run && session.run.error ? `<p class="warn">${esc(session.run.error)}</p>` : ""}
        <div class="trace" id="trace" aria-live="polite"></div>
      </section>
      <section class="panel">
        <h2>Review and memory</h2>
        <div id="proposals">${(proposals.proposals || []).map(proposalHtml).join("") || '<p class="meta">No proposals yet. Run the agent after the transcript has lines.</p>'}</div>
        <h2 style="margin-top:18px">Task list</h2>
        <div class="grid">${session.tasks.length ? session.tasks.map(taskHtml).join("") : '<p class="meta">No committed tasks yet.</p>'}</div>
      </section>
      ${outputsHtml()}`;
  }

  function outputsHtml() {
    return `
      <section class="panel" id="outputs">
        <h2>Team outputs</h2>
        <p class="meta">Read-only. Computed by code from the approved task list; no model call, nothing is changed.</p>
        <h3>Workload</h3>
        ${workloadHtml()}
        <h3 style="margin-top:18px">Who owns it?</h3>
        <form id="owner-form" class="tools">
          <input id="owner-q" class="grow" placeholder="A task (login page, T2) or a person (Ayşe)" value="${esc(ownerAnswer ? ownerAnswer.query : "")}" aria-label="Task or person">
          <button type="submit">Ask</button>
        </form>
        <div id="owner-answer">${ownerHtml()}</div>
        <div class="tools" style="margin-top:18px; align-items:center"><h3 style="margin:0">Meeting notes (draft)</h3>${notesPickerHtml()}</div>
        <div id="notes-box">${notesHtml()}</div>
      </section>`;
  }

  function workloadHtml() {
    if (!load) return '<p class="meta">No workload yet.</p>';
    const rows = load.people.map((person) => {
      const list = person.tasks.map((task) => `${esc(task.task_id)} ${esc(task.description)}${task.due_date ? " · due " + esc(task.due_date) : ""}`).join("<br>");
      return `<tr><td><b>${esc(person.name)}</b><br><span class="meta">${esc(person.role || "")}</span></td><td>${person.open}</td><td>${person.due_soon}</td><td>${person.overdue}</td><td>${person.done}</td><td>${list || '<span class="meta">none</span>'}</td></tr>`;
    }).join("");
    const unassigned = load.unassigned.length
      ? `<p class="warn">No owner: ${load.unassigned.map((task) => esc(task.task_id + " " + task.description)).join("; ")}</p>`
      : "";
    return `<div style="overflow-x:auto"><table class="load"><thead><tr><th>Person</th><th>Open</th><th>Due in ${load.due_soon_days} days</th><th>Overdue</th><th>Done</th><th>Open tasks</th></tr></thead><tbody>${rows}</tbody></table></div>${unassigned}<p class="meta">As of ${esc(load.as_of)}. ${esc(load.note)}</p>`;
  }

  function lineQuoteHtml(line) {
    return `<div class="quote"><small>M${line.meeting_no} ${esc(line.utterance_id)} · ${esc(line.speaker)}</small>${esc(line.text)}</div>`;
  }

  function ownerHtml() {
    const answer = ownerAnswer;
    if (!answer) return "";
    if (answer.error) return `<p class="warn">${esc(answer.error)}</p>`;
    if (answer.kind === "none") return `<p class="meta">${esc(answer.message)}</p>`;
    if (answer.kind === "person") {
      const open = answer.open.map((task) => `<li>${esc(task.task_id)} ${esc(task.description)}${task.due_date ? " · due " + esc(task.due_date) : ""}</li>`).join("");
      const closed = answer.closed.length ? `<p class="meta">Also ${answer.closed.length} closed task${answer.closed.length === 1 ? "" : "s"}.</p>` : "";
      return `<div class="tile"><b>${esc(answer.person)} owns ${answer.open.length} open task${answer.open.length === 1 ? "" : "s"}</b>${open ? `<ul>${open}</ul>` : ""}${closed}</div>`;
    }
    return answer.tasks.map(({ task, history }) => {
      const now = task.owner ? `${esc(task.owner)} owns it` : "Nobody owns it";
      const steps = history.map((step) => {
        const what = step.source === "seed" ? "set up" : esc(step.action || "change");
        const who = step.approved_by ? ` · approved by ${esc(step.approved_by)}` : "";
        const where = step.meeting_no ? `meeting ${step.meeting_no}` : "before the first meeting";
        const answers = step.answers.map((a) => `<div class="quote"><small>${esc(a.clarification_id)} · ${esc(a.answered_by)}</small>${esc(a.answer)}</div>`).join("");
        return `<div style="margin-top:8px"><span class="meta">v${step.version} · ${where} · ${what}${who} · owner ${esc(step.owner || "none")}${step.due_date ? " · due " + esc(step.due_date) : ""} · ${esc(step.status)}</span>${step.lines.map(lineQuoteHtml).join("")}${answers}</div>`;
      }).join("");
      return `<article class="tile"><small>${esc(task.task_id)} · v${task.version} · ${esc(task.status)}</small><b>${esc(task.description)}: ${now}${task.due_date ? ", due " + esc(task.due_date) : ""}</b>${steps}</article>`;
    }).join("");
  }

  function notesPickerHtml() {
    const saved = savedMeetings();
    if (!saved.length) return "";
    const chosen = notesTarget();
    const options = saved.map((meeting) => {
      const label = `Meeting ${String(meeting.meeting_no).padStart(2, "0")} · ${meeting.meeting_date}${meeting.meeting_no === session.meeting_no ? " (current)" : ""}`;
      return `<option value="${meeting.meeting_no}"${meeting.meeting_no === chosen ? " selected" : ""}>${esc(label)}</option>`;
    }).join("");
    return `<select id="notes-meeting" aria-label="Meeting for the notes">${options}</select>`;
  }

  function notesHtml() {
    if (!savedMeetings().length) return '<p class="meta">Run the agent first; the notes come from the saved meeting and its approved changes.</p>';
    if (!notes) return '<p class="meta">No notes yet.</p>';
    return `<pre class="cmd notes" id="notes-text">${esc(notes.markdown)}</pre><div class="tools"><button type="button" id="notes-copy">Copy notes</button><span class="meta" id="notes-state">${notes.pending.length ? notes.pending.length + " proposal" + (notes.pending.length === 1 ? "" : "s") + " not decided yet." : "Draft only; nothing is sent."}</span></div>`;
  }

  function bindOutputs() {
    const form = $("owner-form");
    if (form) {
      form.onsubmit = async (event) => {
        event.preventDefault();
        const q = $("owner-q").value.trim();
        if (!q) return;
        try {
          ownerAnswer = await api("/api/owner?q=" + encodeURIComponent(q));
        } catch (error) {
          ownerAnswer = { query: q, error: error.message };
        }
        $("owner-answer").innerHTML = ownerHtml();
      };
    }
    const picker = $("notes-meeting");
    if (picker) {
      picker.onchange = async () => {
        notesMeeting = Number(picker.value);
        try {
          notes = await api("/api/notes?meeting=" + notesMeeting);
        } catch (error) {
          notes = null;
          fail(error);
        }
        $("notes-box").innerHTML = notesHtml();
        bindNotesCopy();
      };
    }
    bindNotesCopy();
  }

  function bindNotesCopy() {
    const copy = $("notes-copy");
    if (copy) {
      copy.onclick = async () => {
        try {
          await navigator.clipboard.writeText(notes.markdown);
          $("notes-state").textContent = "Copied.";
        } catch {
          $("notes-state").textContent = "Copy failed; select the text and copy it.";
        }
      };
    }
  }

  function importHtml() {
    return `
        <form id="import-form" class="stack" style="margin-top:18px">
          <h3>Paste or upload a transcript</h3>
          <p class="meta">One line per turn, as <b>Speaker: text</b>. Names must match the team. A .txt file fills the box first, so you can check it before you add it.</p>
          <textarea id="import-text" rows="5" aria-label="Transcript text" placeholder="${esc(`${session.coordinator}: Quick updates please.`)}">${esc(transcriptDraft)}</textarea>
          <p class="warn import-error" id="import-error" role="alert" hidden></p>
          <div class="tools">
            <button type="submit" class="primary">Add transcript</button>
            <button type="button" id="import-choose">Choose .txt file</button>
            <input id="import-file" type="file" accept=".txt,text/plain" hidden>
          </div>
        </form>`;
  }

  // UTF-8, or the Turkish Windows encoding that Notepad's "ANSI" option writes.
  function decodeText(buffer) {
    try {
      return new TextDecoder("utf-8", { fatal: true }).decode(buffer);
    } catch {
      return new TextDecoder("windows-1254").decode(buffer);
    }
  }

  function bindImport() {
    const form = $("import-form");
    if (!form) return;
    const box = $("import-text");
    const file = $("import-file");
    const problem = (text) => {
      $("import-error").textContent = text;
      $("import-error").hidden = !text;
    };
    const load = async (chosen) => {
      if (!chosen) return;
      if (!/\.txt$/i.test(chosen.name)) return problem(`${chosen.name} is not a .txt file.`);
      transcriptDraft = decodeText(await chosen.arrayBuffer());
      box.value = transcriptDraft;
      problem("");
    };
    box.oninput = () => { transcriptDraft = box.value; };
    box.ondragover = (event) => event.preventDefault();
    box.ondrop = (event) => {
      if (!event.dataTransfer || !event.dataTransfer.files.length) return;
      event.preventDefault();
      load(event.dataTransfer.files[0]);
    };
    $("import-choose").onclick = () => file.click();
    file.onchange = async () => { await load(file.files[0]); file.value = ""; };
    form.onsubmit = async (event) => {
      event.preventDefault();
      try {
        await api("/api/transcript/import", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ text: box.value }),
        });
        transcriptDraft = "";
        await refreshAll();
      } catch (error) {
        problem(error.message);
      }
    };
  }

  function recordingHtml(rec) {
    const who = rec.speaker ? `${rec.speaker} · ` : "";
    // Only the current meeting can change, and only until its run.
    const open = rec.meeting_no === session.meeting_no && !session.locked;
    const count = session.lines.filter((line) => line.recording_id === rec.id).length;
    const confirm = count ? `Delete with its ${count} line${count === 1 ? "" : "s"}?` : "Delete for good?";
    const remove = open ? `<button type="button" data-rec-delete="${esc(rec.id)}" data-confirm-text="${esc(confirm)}" aria-label="Delete recording ${esc(rec.filename)}">Delete</button>` : "";
    return `<div class="clip"><div><b>${esc(rec.filename)}</b><span class="meta">${esc(who)}${esc(rec.source)} · meeting ${rec.meeting_no}</span></div><div class="clip-end"><audio controls preload="none" src="${esc(rec.url)}"></audio>${remove}</div></div>`;
  }

  function lineHtml(line) {
    const locked = session.locked ? "disabled" : "";
    return `<div class="t-line" data-id="${esc(line.id)}"><b>${esc(line.id)}</b><select data-speaker ${locked}>${speakerOptions(line.speaker)}</select><input data-text value="${esc(line.text)}" ${locked}><div class="line-end"><button type="button" data-save ${locked}>Save</button>${session.locked ? "" : `<button type="button" data-line-delete data-confirm-text="Sure?" aria-label="Delete line ${esc(line.id)}">Delete</button>`}</div></div>`;
  }

  function blockedReason(validation) {
    const blocks = validation.blocks || [];
    if (blocks.length) {
      return blocks.map((issue) => `${issue.code}: ${issue.message}`).join("; ");
    }
    return validation.summary || "An injection rule fired.";
  }

  function proposalHtml(item) {
    const validation = item.validation || {};
    const decision = item.decision;
    const blocked = validation.status === "blocked";
    const sealed = decision === "approve" || decision === "reject";
    const quotes = (item.evidence || []).map((quote) => `<div class="quote"><small>${esc(quote.utterance_id)} · ${esc(quote.speaker || "")}</small>${esc(quote.quote)}</div>`).join("");
    const buttons = sealed ? "" : `<div class="tools"><button type="button" data-decision="approve">Approve</button><button type="button" data-decision="reject">Reject</button><button type="button" data-decision="defer" class="${decision === "defer" ? "on" : ""}">Defer</button></div>`;
    const owner = item.owner ? ` · ${item.owner}` : "";
    const due = item.due_date ? ` · due ${item.due_date}` : "";
    const committed = item.committed ? ` · committed ${item.committed}` : "";
    const reason = blocked
      ? `<p class="warn blocked-reason"><b>Blocked.</b> ${esc(blockedReason(validation))}. Type yes to approve it.</p>`
      : `<span class="meta">${esc(validation.summary || "")}</span>`;
    const flag = blocked ? ' data-blocked="1"' : "";
    return `<article class="tile" data-proposal="${esc(item.proposal_id)}"${flag}><small>${esc(item.proposal_id)} · ${esc(item.action)}${esc(owner)}${esc(due)}</small><b>${esc(item.task_description)}</b><span class="badge ${esc(validation.status)}">${esc(validation.status || "pending")}</span> ${reason}<div>${quotes}</div><p class="meta">${esc(decision || "Pending")}${esc(committed)}${item.note ? " · " + esc(item.note) : ""}</p>${buttons}</article>`;
  }

  function taskHtml(task) {
    const bits = [task.owner, task.due_date, task.status, "v" + task.version].filter(Boolean).join(" · ");
    return `<div class="tile"><small>${esc(task.task_id)}</small><b>${esc(task.description)}</b><span class="meta">${esc(bits)}</span></div>`;
  }

  // Two clicks: the first one asks on the button itself, the second one deletes.
  function bindDelete(button, path) {
    let timer = null;
    button.onclick = async () => {
      if (!timer) {
        button.textContent = button.dataset.confirmText;
        button.classList.add("danger");
        timer = setTimeout(() => {
          timer = null;
          button.textContent = "Delete";
          button.classList.remove("danger");
        }, 4000);
        return;
      }
      clearTimeout(timer);
      timer = null;
      button.disabled = true;
      try {
        await api(path, { method: "DELETE" });
        await refreshAll();
      } catch (error) {
        button.disabled = false;
        fail(error);
      }
    };
  }

  function bindLive() {
    document.querySelectorAll("[data-line-delete]").forEach((button) => {
      bindDelete(button, "/api/transcript/lines/" + encodeURIComponent(button.closest(".t-line").dataset.id));
    });
    document.querySelectorAll("[data-rec-delete]").forEach((button) => {
      bindDelete(button, "/api/audio/" + encodeURIComponent(button.dataset.recDelete));
    });
    document.querySelectorAll("[data-save]").forEach((button) => {
      button.onclick = async () => {
        const row = button.closest(".t-line");
        try {
          await api("/api/transcript/lines/" + encodeURIComponent(row.dataset.id), {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              speaker: row.querySelector("[data-speaker]").value,
              text: row.querySelector("[data-text]").value,
            }),
          });
          await refreshAll();
        } catch (error) {
          fail(error);
        }
      };
    });
    bindImport();
    $("line-form").onsubmit = async (event) => {
      event.preventDefault();
      try {
        await api("/api/transcript/lines", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ speaker: $("new-speaker").value, text: $("new-text").value }),
        });
        await refreshAll();
      } catch (error) {
        fail(error);
      }
    };
    $("clip-form").onsubmit = async (event) => {
      event.preventDefault();
      const file = $("clip-file").files[0];
      if (!file) return fail(new Error("Choose an audio file first."));
      const data = new FormData();
      data.append("file", file);
      data.append("speaker", $("clip-speaker").value);
      await sendAudio("/api/audio/clip", data);
    };
    bindTracks();
    $("run-agent").onclick = async () => {
      traceLines = [];
      paintTrace();
      try {
        await api("/api/runs", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ system: $("system").value }),
        });
        await refreshAll();
      } catch (error) {
        fail(error);
      }
    };
    const next = $("next-meeting");
    if (next) {
      next.onclick = async () => {
        try {
          await api("/api/meetings/next", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ meeting_date: $("next-date").value }),
          });
          await refreshAll();
        } catch (error) {
          fail(error);
        }
      };
    }
    document.querySelectorAll("[data-decision]").forEach((button) => {
      button.onclick = async () => {
        const card = button.closest("[data-proposal]");
        if (button.dataset.decision === "approve" && card.dataset.blocked === "1") {
          openBlockedConfirm(card);
          return;
        }
        await postDecision(card.dataset.proposal, { decision: button.dataset.decision });
      };
    });
  }

  function openBlockedConfirm(card) {
    const existing = card.querySelector("[data-blocked-confirm]");
    if (existing) {
      const input = existing.querySelector("[data-confirm-blocked]");
      if (input) input.focus();
      return;
    }
    const form = document.createElement("form");
    form.className = "stack blocked-confirm";
    form.setAttribute("data-blocked-confirm", "");
    const fieldId = "confirm-" + card.dataset.proposal;
    form.innerHTML = `<p class="warn blocked-confirm-error" data-confirm-error hidden></p><div class="tools"><label class="meta" for="${esc(fieldId)}">Type yes to approve this blocked proposal.</label><input id="${esc(fieldId)}" data-confirm-blocked autocomplete="off" spellcheck="false" placeholder="yes" aria-label="Type yes to approve this blocked proposal"><button type="submit" class="primary">Confirm approval</button></div>`;
    form.onsubmit = async (event) => {
      event.preventDefault();
      const typed = form.querySelector("[data-confirm-blocked]").value;
      if (typed !== "yes") {
        showConfirmError(form, "Type yes exactly to approve a blocked proposal.");
        return;
      }
      await postDecision(card.dataset.proposal, { decision: "approve", confirm_blocked: "yes" }, form);
    };
    const tools = card.querySelector(".tools");
    (tools || card).insertAdjacentElement("afterend", form);
    form.querySelector("[data-confirm-blocked]").focus();
  }

  function showConfirmError(form, message) {
    const node = form.querySelector("[data-confirm-error]");
    if (!node) return;
    node.hidden = false;
    node.textContent = message;
  }

  async function postDecision(proposalId, body, form) {
    try {
      await api("/api/proposals/" + encodeURIComponent(proposalId) + "/decision", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      await refreshAll();
    } catch (error) {
      fail(error);
      if (form) showConfirmError(form, error && error.message ? error.message : String(error || ""));
    }
  }

  // ---------- speaker tracks: drag and drop, or choose files ----------
  function trackKey(file) {
    return `${file.name}|${file.size}|${file.lastModified}`;
  }

  function addTrackFiles(fileList) {
    const skipped = [];
    for (const file of fileList) {
      const ext = (file.name.match(/\.[^.]+$/) || [""])[0].toLowerCase();
      if (!TRACK_TYPES.includes(ext)) {
        skipped.push(file.name);
        continue;
      }
      const key = trackKey(file);
      if (pendingTracks.some((t) => t.key === key)) continue;
      const guessed = guessSpeaker(file.name);
      const track = { key, file, url: URL.createObjectURL(file), speaker: guessed, guessed: Boolean(guessed), seconds: null };
      pendingTracks.push(track);
      const probe = new Audio();
      probe.preload = "metadata";
      probe.onloadedmetadata = () => {
        track.seconds = Number.isFinite(probe.duration) ? probe.duration : null;
        paintTracks();
      };
      probe.src = track.url;
    }
    if (skipped.length) {
      fail(new Error(`Not added (use .wav, .mp3 or .m4a): ${skipped.join(", ")}`));
    }
    paintTracks();
  }

  function clearTracks() {
    pendingTracks.forEach((t) => URL.revokeObjectURL(t.url));
    pendingTracks = [];
  }

  function trackProblems() {
    const missing = pendingTracks.filter((t) => !t.speaker).map((t) => t.file.name);
    const counts = {};
    pendingTracks.forEach((t) => { if (t.speaker) counts[t.speaker] = (counts[t.speaker] || 0) + 1; });
    const twice = Object.keys(counts).filter((name) => counts[name] > 1);
    const members = ((session && session.members) || []).map((m) => m.name);
    const silent = members.filter((name) => !counts[name]);
    return { missing, twice, silent };
  }

  function minutes(seconds) {
    if (seconds == null) return "…";
    const s = Math.round(seconds);
    return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
  }

  function paintTracks() {
    const box = $("track-list");
    if (!box) return;
    if (!pendingTracks.length) {
      box.innerHTML = "";
      return;
    }
    const members = ((session && session.members) || []).map((m) => m.name);
    const rows = pendingTracks.map((t, index) => {
      const options = [`<option value=""${t.speaker ? "" : " selected"}>Choose speaker</option>`]
        .concat(members.map((name) => `<option value="${esc(name)}"${name === t.speaker ? " selected" : ""}>${esc(name)}</option>`))
        .join("");
      const how = !t.speaker
        ? '<span class="badge invalid">no speaker</span>'
        : (t.guessed ? '<span class="badge">from file name</span>' : '<span class="badge">chosen</span>');
      return `<div class="track-row" data-index="${index}">
        <span class="grow track-name" title="${esc(t.file.name)}">${esc(t.file.name)}</span>
        <span class="meta">${minutes(t.seconds)}</span>
        <audio controls preload="none" src="${t.url}" aria-label="Play ${esc(t.file.name)}"></audio>
        <select data-track-speaker="${index}" aria-label="Speaker for ${esc(t.file.name)}" ${tracksBusy ? "disabled" : ""}>${options}</select>
        ${how}
        <button type="button" data-track-remove="${index}" aria-label="Remove ${esc(t.file.name)}" ${tracksBusy ? "disabled" : ""}>Remove</button>
      </div>`;
    }).join("");
    const { missing, twice, silent } = trackProblems();
    const notes = [];
    if (missing.length) notes.push(`<p class="warn">Choose a speaker for: ${esc(missing.join(", "))}.</p>`);
    if (twice.length) notes.push(`<p class="warn">More than one file is set to ${esc(twice.join(", "))}. Each speaker needs one track.</p>`);
    if (silent.length) notes.push(`<p class="meta">No track for ${esc(silent.join(", "))}. That is fine if they did not speak.</p>`);
    const ready = !missing.length && !twice.length && !tracksBusy;
    const label = tracksBusy
      ? `Transcribing ${pendingTracks.length} track${pendingTracks.length === 1 ? "" : "s"}…`
      : `Transcribe ${pendingTracks.length} track${pendingTracks.length === 1 ? "" : "s"}`;
    box.innerHTML = `<div class="stack">${rows}</div>${notes.join("")}
      <div class="tools"><button type="submit" class="primary" ${ready ? "" : "disabled"}>${label}</button>
      <button type="button" id="track-clear" ${tracksBusy ? "disabled" : ""}>Clear</button>
      <span class="meta" id="track-state">${tracksBusy ? "faster-whisper is transcribing each track; the lines appear in time order." : ""}</span></div>`;
    box.querySelectorAll("[data-track-speaker]").forEach((select) => {
      select.onchange = () => {
        const t = pendingTracks[Number(select.dataset.trackSpeaker)];
        t.speaker = select.value;
        t.guessed = false;
        paintTracks();
      };
    });
    box.querySelectorAll("[data-track-remove]").forEach((button) => {
      button.onclick = () => {
        const [t] = pendingTracks.splice(Number(button.dataset.trackRemove), 1);
        if (t) URL.revokeObjectURL(t.url);
        paintTracks();
      };
    });
    $("track-clear").onclick = () => { clearTracks(); paintTracks(); };
  }

  function bindTracks() {
    const zone = $("track-zone");
    const input = $("track-files");
    if (!zone || !input) return;
    const off = () => session.locked || tracksBusy;
    zone.onclick = (event) => { if (event.target !== input && !off()) input.click(); };
    zone.onkeydown = (event) => {
      if ((event.key === "Enter" || event.key === " ") && !off()) {
        event.preventDefault();
        input.click();
      }
    };
    input.onchange = () => { addTrackFiles([...input.files]); input.value = ""; };
    zone.ondragover = (event) => {
      event.preventDefault();
      if (!off()) zone.classList.add("over");
    };
    zone.ondragleave = () => zone.classList.remove("over");
    zone.ondrop = (event) => {
      event.preventDefault();
      zone.classList.remove("over");
      if (off()) return;
      addTrackFiles([...(event.dataTransfer && event.dataTransfer.files ? event.dataTransfer.files : [])]);
    };
    $("track-form").onsubmit = async (event) => {
      event.preventDefault();
      const { missing, twice } = trackProblems();
      if (!pendingTracks.length || missing.length || twice.length || tracksBusy) return;
      const data = new FormData();
      pendingTracks.forEach((t) => data.append("files", t.file, t.file.name));
      data.append("speakers", JSON.stringify(pendingTracks.map((t) => t.speaker)));
      tracksBusy = true;
      paintTracks();
      try {
        await api("/api/audio/tracks", { method: "POST", body: data });
        clearTracks();
        tracksBusy = false;
        await refreshAll();
      } catch (error) {
        tracksBusy = false;
        paintTracks();
        fail(error);
        // The page's error line is far above this form, so say it next to the button too.
        const state = $("track-state");
        if (state) state.textContent = error.message;
      }
    };
    paintTracks();
  }

  function guessSpeaker(filename) {
    const stem = filename.replace(/\.[^.]+$/, "").replace(/[_-]+/g, " ").trim().toLowerCase();
    for (const member of session.members || []) {
      const names = [member.name, ...(member.aliases || [])].map((name) => name.toLowerCase());
      if (names.includes(stem)) return member.name;
    }
    return "";
  }

  async function sendAudio(path, data) {
    try {
      await api(path, { method: "POST", body: data });
      await refreshAll();
    } catch (error) {
      fail(error);
    }
  }

  function fail(error) {
    const node = $("live-error");
    if (!node) return;
    node.textContent = error && error.message ? error.message : String(error || "");
  }

  function listen(runId) {
    if (listening === runId) return;
    if (listening) return;
    listening = runId;
    const source = new EventSource("/api/runs/" + encodeURIComponent(runId) + "/events");
    source.onmessage = (event) => {
      let data;
      try {
        data = JSON.parse(event.data);
      } catch {
        return;
      }
      if (data.stage === "stream" && data.event === "end") {
        source.close();
        listening = null;
        refreshAll().catch(fail);
        return;
      }
      traceLines.push(describe(data));
      paintTrace();
    };
    source.onerror = () => {
      source.close();
      if (listening === runId) {
        listening = null;
        refreshAll().catch(fail);
      }
    };
  }

  function describe(event) {
    const parts = [`${event.stage} · ${event.event}`];
    if (event.route) parts.push(event.route_label || event.route);
    if (event.reasons && event.reasons.length) parts.push(event.reasons.join(", "));
    if (event.team_count != null) parts.push(`${event.team_count} members`);
    if (event.task_count != null) parts.push(`${event.task_count} tasks`);
    if (Array.isArray(event.ranked)) {
      parts.push(event.ranked.length
        ? event.ranked.map((row) => `${row.task_id} ${Number(row.score).toFixed(2)}`).join(", ")
        : "no open tasks");
    }
    if (event.tool) parts.push(event.tool);
    if (event.candidate_count != null) parts.push(`${event.candidate_count} candidates`);
    if (event.latency_ms != null) parts.push(`${event.latency_ms} ms`);
    if (event.prompt_tokens != null || event.output_tokens != null) {
      parts.push(`${event.prompt_tokens ?? 0} in / ${event.output_tokens ?? 0} out tokens`);
    }
    if (event.reason) parts.push(event.reason);
    if (event.stop_reason) parts.push(event.stop_reason);
    if (event.proposal && event.proposal.action) {
      parts.push(`${event.proposal.action} ${event.proposal.task_description || ""}`.trim());
    }
    if (event.detail) parts.push(event.detail);
    if (event.error) parts.push(event.error);
    return parts.join(" — ");
  }

  function paintTrace() {
    const node = $("trace");
    if (!node) return;
    node.innerHTML = traceLines.length
      ? traceLines.map((line) => `<div>${esc(line)}</div>`).join("")
      : "<div>The trace appears here while the meeting runs: extract, match, route, agent steps, validation, latency and tokens.</div>";
    node.scrollTop = node.scrollHeight;
  }

  $("mode-replay").onclick = () => setMode("replay");
  $("mode-live").onclick = () => setMode("live");
  if (location.hash === "#live") setMode("live");
})();
