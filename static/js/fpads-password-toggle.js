(() => {
  "use strict";
  const passwordNames = new Set([
    "password", "current_password", "new_password", "confirm_password", "confirm"
  ]);

  document.querySelectorAll('input[type="password"]').forEach((input) => {
    if (!passwordNames.has(input.name) || input.dataset.visibilityReady) return;
    input.dataset.visibilityReady = "true";
    const field = document.createElement("span");
    field.className = "password-field";
    input.before(field);
    field.append(input);

    const toggle = document.createElement("button");
    toggle.type = "button";
    toggle.className = "password-toggle";
    const label = input.labels && input.labels.length ? input.labels[0].textContent.trim() : "Password";
    const update = () => {
      const visible = input.type === "text";
      toggle.textContent = visible ? "Hide" : "Show";
      toggle.setAttribute("aria-label", `${visible ? "Hide" : "Show"} ${label}`);
      toggle.setAttribute("aria-pressed", String(visible));
    };
    if (input.id) toggle.setAttribute("aria-controls", input.id);
    toggle.addEventListener("click", () => {
      input.type = input.type === "password" ? "text" : "password";
      update();
    });
    update();
    field.append(toggle);
  });
})();
