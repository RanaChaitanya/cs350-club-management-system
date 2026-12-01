document.addEventListener("DOMContentLoaded", () => {
  const container = document.getElementById("parts-formset-rows");
  const addButton = document.getElementById("add-part-row");
  const emptyTemplate = document.getElementById("empty-part-form");
  const totalFormsInput = document.getElementById("id_parts-TOTAL_FORMS");

  if (!container || !addButton || !emptyTemplate || !totalFormsInput) {
    return;
  }

  function wireRemoveButton(row) {
    const removeBtn = row.querySelector(".remove-part-row");
    if (!removeBtn) return;

    removeBtn.addEventListener("click", () => {
      const idInput = row.querySelector('input[name$="-id"]');
      const deleteCheckbox = row.querySelector('input[name$="-DELETE"]');

      if (idInput && idInput.value && deleteCheckbox) {
        deleteCheckbox.checked = true;
        row.classList.add("d-none");
      } else {
        row.remove();
      }
    });
  }

  container.querySelectorAll(".part-form-row").forEach(wireRemoveButton);

  addButton.addEventListener("click", () => {
    const nextIndex = parseInt(totalFormsInput.value, 10);
    const html = emptyTemplate.innerHTML.replace(/__prefix__/g, String(nextIndex));
    const wrapper = document.createElement("div");
    wrapper.innerHTML = html.trim();
    const newRow = wrapper.firstElementChild;
    if (!newRow) return;

    container.appendChild(newRow);
    totalFormsInput.value = String(nextIndex + 1);
    wireRemoveButton(newRow);
  });
});
