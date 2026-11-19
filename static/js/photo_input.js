function initPhotoUpload(root) {
    if (root.dataset.initialized === "true") return;
    root.dataset.initialized = "true";

    const gallery = root.querySelector("[data-photo-gallery]");
    const camera = root.querySelector("[data-photo-camera]");
    const cameraButton = root.querySelector("[data-photo-camera-button]");
    const previews = root.querySelector("[data-photo-previews]");
    const counter = root.querySelector("[data-photo-count]");
    const error = root.querySelector("[data-photo-error]");
    const max = Number(root.dataset.maxPhotos || 5);
    const min = Number(root.dataset.minPhotos || 0);
    const maxBytes = 10 * 1024 * 1024;
    const allowed = new Set(["image/jpeg", "image/png", "image/webp"]);
    const selected = [];
    let objectUrls = [];

    function showError(message) {
        error.textContent = message;
        error.classList.toggle("d-none", !message);
    }

    function syncInput() {
        const transfer = new DataTransfer();
        selected.forEach(file => {
            transfer.items.add(file);
        });
        gallery.files = transfer.files;
    }

    function render() {
        objectUrls.forEach(url => URL.revokeObjectURL(url));
        objectUrls = [];

        previews.replaceChildren();
        counter.textContent = `${selected.length} / ${max}`;

        selected.forEach((file, index) => {
            const tile = document.createElement("div");
            tile.className = "photo-preview";
            const img = document.createElement("img");
            const url = URL.createObjectURL(file);

            objectUrls.push(url);
            img.src = url;
            img.alt = `Selected photo ${index + 1}`;

            const label = document.createElement("div");
            label.className = "photo-preview-name";
            label.textContent = file.name;
            label.title = file.name;

            const remove = document.createElement("button");
            remove.type = "button";
            remove.className = "btn btn-outline-secondary btn-sm w-100";
            remove.textContent = "Remove";
            remove.setAttribute("aria-label", `Remove ${file.name}`);

            remove.addEventListener("click", () => {
                selected.splice(index, 1);
                syncInput();
                render();
                showError("");
            });

            tile.append(img, label, remove);
            previews.append(tile);
        });
    }

    function addPhotos(files) {
        let warning = "";

        for (const file of Array.from(files)) {
            if (!allowed.has(file.type)) {
                warning = `${file.name}: use JPG, PNG, or WebP.`;
                continue;
            }

            if (file.size > maxBytes) {
                warning = `${file.name}: maximum 10 MB per photo.`;
                continue;
            }

            if (selected.some(existing => existing.name === file.name && existing.size === file.size && existing.lastModified === file.lastModified)) {
                continue;
            }

            if (selected.length >= max) {
                warning = `Maximum ${max} photos.`;
                break;
            }

            selected.push(file);
        }

        syncInput();
        render();
        showError(warning);
    }

    gallery.addEventListener("change", () => {
        addPhotos(gallery.files);
    });

    camera.addEventListener("change", () => {
        addPhotos(camera.files);
        camera.value = "";
    });

    cameraButton.hidden = false;
    cameraButton.addEventListener("click", () => {
        camera.click();
    });

    const form = root.closest("form");

    if (form) {
        form.addEventListener("submit", event => {
            if (selected.length < min) {
                event.preventDefault();
                showError(`Add at least ${min} photo${min === 1 ? "" : "s"}.`);
                gallery.focus();
            }
        });
    }
}

function initPhotoUploads(scope = document) {
    if (scope.matches?.("[data-photo-upload]")) initPhotoUpload(scope);
    scope.querySelectorAll("[data-photo-upload]").forEach(initPhotoUpload);
}

document.addEventListener("DOMContentLoaded", () => {
    initPhotoUploads();
});

document.body.addEventListener("htmx:load", event => {
    initPhotoUploads(event.detail.elt);
});
