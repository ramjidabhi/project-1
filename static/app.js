(() => {
  const HABIT_COLORS = ["#0ea5e9", "#8b5cf6", "#10b981", "#f59e0b", "#ec4899", "#4f46e5"];

  const state = {
    tasks: [],
    habits: [],
    filter: "all",
    selectedColor: HABIT_COLORS[0],
  };

  const els = {
    todayLabel: document.getElementById("today-label"),
    tasksSummary: document.getElementById("tasks-summary"),
    habitsSummary: document.getElementById("habits-summary"),
    tasksPct: document.getElementById("tasks-pct"),
    habitsPct: document.getElementById("habits-pct"),
    tasksProgress: document.getElementById("tasks-progress"),
    habitsProgress: document.getElementById("habits-progress"),
    taskForm: document.getElementById("task-form"),
    taskInput: document.getElementById("task-input"),
    taskPriority: document.getElementById("task-priority"),
    taskList: document.getElementById("task-list"),
    taskEmpty: document.getElementById("task-empty"),
    countAll: document.getElementById("count-all"),
    countActive: document.getElementById("count-active"),
    countDone: document.getElementById("count-done"),
    filterBtns: document.querySelectorAll(".filter-btn"),
    habitForm: document.getElementById("habit-form"),
    habitInput: document.getElementById("habit-input"),
    colorSwatches: document.getElementById("color-swatches"),
    habitList: document.getElementById("habit-list"),
    habitEmpty: document.getElementById("habit-empty"),
    themeToggle: document.getElementById("theme-toggle"),
    themeIcon: document.getElementById("theme-icon"),
    toast: document.getElementById("toast"),
  };

  let toastTimer = null;

  function showToast(message, isError = false) {
    els.toast.textContent = message;
    els.toast.classList.toggle("error", isError);
    els.toast.classList.remove("hidden");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => els.toast.classList.add("hidden"), 2800);
  }

  async function api(path, options = {}) {
    const res = await fetch(path, {
      headers: { "Content-Type": "application/json" },
      ...options,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.error || `Request failed (${res.status})`);
    }
    return data;
  }

  function applyTheme(theme) {
    document.documentElement.setAttribute("data-theme", theme);
    els.themeIcon.textContent = theme === "dark" ? "☀" : "☾";
    localStorage.setItem("dayboard-theme", theme);
  }

  function initTheme() {
    const saved = localStorage.getItem("dayboard-theme");
    if (saved === "dark" || saved === "light") {
      applyTheme(saved);
    } else if (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches) {
      applyTheme("dark");
    } else {
      applyTheme("light");
    }
  }

  function renderSwatches() {
    els.colorSwatches.innerHTML = "";
    HABIT_COLORS.forEach((color) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "swatch" + (color === state.selectedColor ? " selected" : "");
      btn.style.backgroundColor = color;
      btn.setAttribute("role", "radio");
      btn.setAttribute("aria-label", `Color ${color}`);
      btn.setAttribute("aria-checked", String(color === state.selectedColor));
      btn.addEventListener("click", () => {
        state.selectedColor = color;
        renderSwatches();
      });
      els.colorSwatches.appendChild(btn);
    });
  }

  function sortTasks(tasks) {
    const rank = { high: 3, medium: 2, low: 1 };
    return [...tasks].sort((a, b) => {
      if (a.done !== b.done) return a.done ? 1 : -1;
      if (rank[a.priority] !== rank[b.priority]) return rank[b.priority] - rank[a.priority];
      return b.id - a.id;
    });
  }

  function renderSummary() {
    const totalTasks = state.tasks.length;
    const doneTasks = state.tasks.filter((t) => t.done).length;
    const taskPct = totalTasks ? Math.round((doneTasks / totalTasks) * 100) : 0;

    els.tasksSummary.textContent = `${doneTasks}/${totalTasks} tasks`;
    els.tasksPct.textContent = `${taskPct}%`;
    els.tasksProgress.style.width = `${taskPct}%`;

    els.countAll.textContent = String(totalTasks);
    els.countActive.textContent = String(totalTasks - doneTasks);
    els.countDone.textContent = String(doneTasks);

    const totalHabits = state.habits.length;
    const doneHabits = state.habits.filter((h) => h.completed_today).length;
    const habitPct = totalHabits ? Math.round((doneHabits / totalHabits) * 100) : 0;

    els.habitsSummary.textContent = `${doneHabits}/${totalHabits} habits`;
    els.habitsPct.textContent = `${habitPct}%`;
    els.habitsProgress.style.width = `${habitPct}%`;
  }

  function renderTasks() {
    const sorted = sortTasks(state.tasks);
    const filtered = sorted.filter((task) => {
      if (state.filter === "active") return !task.done;
      if (state.filter === "done") return task.done;
      return true;
    });

    els.taskList.innerHTML = "";
    els.taskEmpty.classList.toggle("hidden", filtered.length > 0);

    filtered.forEach((task) => {
      const li = document.createElement("li");
      li.className = "task-item" + (task.done ? " done" : "");

      const checkBtn = document.createElement("button");
      checkBtn.type = "button";
      checkBtn.className = "check-btn";
      checkBtn.textContent = task.done ? "✓" : "";
      checkBtn.setAttribute("aria-label", task.done ? "Mark task incomplete" : "Mark task complete");
      checkBtn.addEventListener("click", async () => {
        try {
          const updated = await api(`/api/tasks/${task.id}`, {
            method: "PATCH",
            body: JSON.stringify({ done: !task.done }),
          });
          state.tasks = state.tasks.map((t) => (t.id === updated.id ? updated : t));
          renderTasks();
          renderSummary();
        } catch (err) {
          showToast(err.message, true);
        }
      });

      const title = document.createElement("span");
      title.className = "task-title";
      title.textContent = task.title;

      const badge = document.createElement("span");
      badge.className = `priority priority-${task.priority}`;
      badge.textContent = task.priority;

      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "delete-btn";
      delBtn.textContent = "×";
      delBtn.title = "Delete task";
      delBtn.setAttribute("aria-label", `Delete ${task.title}`);
      delBtn.addEventListener("click", async () => {
        try {
          await api(`/api/tasks/${task.id}`, { method: "DELETE" });
          state.tasks = state.tasks.filter((t) => t.id !== task.id);
          renderTasks();
          renderSummary();
        } catch (err) {
          showToast(err.message, true);
        }
      });

      li.append(checkBtn, title, badge, delBtn);
      els.taskList.appendChild(li);
    });
  }

  function renderHabits() {
    els.habitList.innerHTML = "";
    els.habitEmpty.classList.toggle("hidden", state.habits.length > 0);

    state.habits.forEach((habit) => {
      const li = document.createElement("li");
      li.className = "habit-item";

      const top = document.createElement("div");
      top.className = "habit-top";

      const meta = document.createElement("div");
      meta.className = "habit-meta";

      const dot = document.createElement("span");
      dot.className = "habit-dot";
      dot.style.backgroundColor = habit.color;

      const name = document.createElement("span");
      name.className = "habit-name";
      name.textContent = habit.name;

      meta.append(dot, name);

      const actions = document.createElement("div");
      actions.className = "habit-actions";

      const streak = document.createElement("span");
      streak.className = "streak-badge" + (habit.streak > 0 ? " hot" : "");
      streak.textContent = habit.streak > 0 ? `${habit.streak}d streak` : "0d streak";

      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "delete-btn";
      delBtn.textContent = "×";
      delBtn.title = "Delete habit";
      delBtn.setAttribute("aria-label", `Delete ${habit.name}`);
      delBtn.addEventListener("click", async () => {
        try {
          await api(`/api/habits/${habit.id}`, { method: "DELETE" });
          state.habits = state.habits.filter((h) => h.id !== habit.id);
          renderHabits();
          renderSummary();
        } catch (err) {
          showToast(err.message, true);
        }
      });

      actions.append(streak, delBtn);
      top.append(meta, actions);

      const daysGrid = document.createElement("div");
      daysGrid.className = "days-grid";

      habit.days.forEach((day) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className =
          "day-btn" + (day.done ? " done" : "") + (day.is_today ? " today" : "");
        if (day.done) {
          btn.style.backgroundColor = habit.color;
        }
        btn.title = `${habit.name} — ${day.date}`;
        btn.setAttribute("aria-pressed", String(day.done));

        const wd = document.createElement("span");
        wd.className = "day-weekday";
        wd.textContent = day.is_today ? "Today" : day.weekday;

        const num = document.createElement("span");
        num.className = "day-num";
        num.textContent = String(day.day_num);

        btn.append(wd, num);
        btn.addEventListener("click", async () => {
          try {
            const updated = await api(`/api/habits/${habit.id}/toggle`, {
              method: "POST",
              body: JSON.stringify({ date: day.date }),
            });
            state.habits = state.habits.map((h) => (h.id === updated.id ? updated : h));
            renderHabits();
            renderSummary();
          } catch (err) {
            showToast(err.message, true);
          }
        });

        daysGrid.appendChild(btn);
      });

      li.append(top, daysGrid);
      els.habitList.appendChild(li);
    });
  }

  async function loadInitialState() {
    try {
      const data = await api("/api/state");
      els.todayLabel.textContent = data.today_label;
      state.tasks = data.tasks;
      state.habits = data.habits;
      renderTasks();
      renderHabits();
      renderSummary();
    } catch (err) {
      els.todayLabel.textContent = "Could not load data";
      showToast(err.message, true);
    }
  }

  // Event listeners
  els.themeToggle.addEventListener("click", () => {
    const current = document.documentElement.getAttribute("data-theme");
    applyTheme(current === "dark" ? "light" : "dark");
  });

  els.filterBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      state.filter = btn.dataset.filter;
      els.filterBtns.forEach((b) => b.classList.toggle("active", b === btn));
      renderTasks();
    });
  });

  els.taskForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const title = els.taskInput.value.trim();
    if (!title) return;
    try {
      const task = await api("/api/tasks", {
        method: "POST",
        body: JSON.stringify({ title, priority: els.taskPriority.value }),
      });
      state.tasks.push(task);
      els.taskInput.value = "";
      renderTasks();
      renderSummary();
    } catch (err) {
      showToast(err.message, true);
    }
  });

  els.habitForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const name = els.habitInput.value.trim();
    if (!name) return;
    try {
      const habit = await api("/api/habits", {
        method: "POST",
        body: JSON.stringify({ name, color: state.selectedColor }),
      });
      state.habits.push(habit);
      els.habitInput.value = "";
      renderHabits();
      renderSummary();
    } catch (err) {
      showToast(err.message, true);
    }
  });

  initTheme();
  renderSwatches();
  loadInitialState();
})();
