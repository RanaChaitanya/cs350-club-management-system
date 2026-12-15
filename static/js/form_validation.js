const nativeFieldErrors = new WeakMap();

document.addEventListener("invalid", event => {
    const field = event.target;
    if (!field.id || !field.form || !field.matches(".app-main :is(.form-control, .form-select)")) {
        return;
    }

    event.preventDefault();
    let feedback = nativeFieldErrors.get(field);
    if (!feedback) {
        const error = document.createElement("div");
        error.id = `${field.id}-native-error`;
        error.className = "app-inline-error";
        error.setAttribute("role", "alert");
        field.after(error);

        const description = field.getAttribute("aria-describedby");
        feedback = { error, description, invalid: field.getAttribute("aria-invalid") };
        nativeFieldErrors.set(field, feedback);
        field.setAttribute("aria-describedby", [description, error.id].filter(Boolean).join(" "));
        field.setAttribute("aria-invalid", "true");
    }

    feedback.error.textContent = field.validity.valueMissing
        ? "This field is required."
        : `Enter a valid ${field.type === "date" ? "date" : "value"}.`;

    const firstInvalid = Array.from(field.form.elements).find(
        control => control.willValidate && !control.validity.valid
    );
    if (field === firstInvalid) field.focus();
}, true);

document.addEventListener("input", event => {
    const field = event.target;
    const feedback = nativeFieldErrors.get(field);
    if (!feedback) return;

    feedback.error.remove();
    for (const [attribute, previous] of [
        ["aria-describedby", feedback.description],
        ["aria-invalid", feedback.invalid],
    ]) {
        if (previous === null) field.removeAttribute(attribute);
        else field.setAttribute(attribute, previous);
    }
    nativeFieldErrors.delete(field);
});
