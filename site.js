async function showRelease() {
  const response = await fetch("source.json");
  if (!response.ok) return;
  const source = await response.json();
  const app = source.apps.find(({ bundleIdentifier }) => bundleIdentifier === "art.orrpunk.mpcchop");
  if (!app?.versions.length) return;
  const latest = app.versions[0];
  document.querySelector("#download").href = latest.downloadURL;
  document.querySelector("#release-meta").textContent =
    `Free beta · ${latest.version} (${latest.buildVersion}) · iOS and iPadOS ${latest.minOSVersion}+`;
  const notes = app.versions.map(version => {
    const item = document.createElement("article");
    item.className = "release-item";
    const title = document.createElement("h3");
    title.textContent = `${version.version} (build ${version.buildVersion})`;
    const date = document.createElement("time");
    date.dateTime = version.date;
    date.className = "note";
    date.textContent = version.date.slice(0, 10);
    const description = document.createElement("p");
    description.textContent = version.localizedDescription ?? "";
    item.append(title, date, description);
    return item;
  });
  document.querySelector("#versions").replaceChildren(...notes);
}

showRelease().catch(() => {
  // Retain the GitHub Releases links if source.json is temporarily unavailable.
});

if (navigator.clipboard?.writeText) {
  const button = document.querySelector("#copy-source");
  const sourceUrl = document.querySelector("#source-url");
  const status = document.querySelector("#copy-status");
  button.hidden = false;
  button.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(sourceUrl.href);
      status.textContent = "Source URL copied";
    } catch {
      status.textContent = "Copy the source link above manually.";
    }
  });
}

function setupGallery() {
  const track = document.querySelector("#gallery-track");
  const section = track.closest(".screens");
  const slides = [...track.querySelectorAll("figure")];
  const links = slides.map(slide => slide.querySelector("a"));
  const controls = section.querySelector(".gallery-controls");
  const count = controls.querySelector(".gallery-count");
  const thumbnailStrip = section.querySelector(".gallery-thumbnails");
  let activeIndex = -1;

  function showSlide(index) {
    const wrapped = (index + slides.length) % slides.length;
    track.scrollTo({ left: slides[wrapped].offsetLeft });
    syncSlide();
  }

  const thumbnails = slides.map((slide, index) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "gallery-thumb";
    button.setAttribute("aria-label", slide.querySelector("figcaption").textContent);
    button.setAttribute("aria-controls", track.id);
    const image = slide.querySelector("img").cloneNode();
    image.alt = "";
    button.append(image);
    button.addEventListener("click", () => showSlide(index));
    return button;
  });

  function syncSlide() {
    const index = Math.round(track.scrollLeft / track.clientWidth);
    if (index === activeIndex || !slides[index]) return;
    activeIndex = index;
    thumbnails.forEach((button, position) => {
      button.setAttribute("aria-current", position === index ? "true" : "false");
      links[position].tabIndex = position === index ? 0 : -1;
    });
    count.textContent = `${index + 1} / ${slides.length}`;
  }

  controls.querySelector(".gallery-prev").addEventListener("click", () => showSlide(activeIndex - 1));
  controls.querySelector(".gallery-next").addEventListener("click", () => showSlide(activeIndex + 1));
  section.addEventListener("keydown", event => {
    if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    event.preventDefault();
    showSlide(activeIndex + (event.key === "ArrowLeft" ? -1 : 1));
    if (links.includes(event.target)) links[activeIndex].focus({ preventScroll: true });
  });
  track.addEventListener("scroll", syncSlide, { passive: true });
  thumbnailStrip.replaceChildren(...thumbnails);
  track.dataset.ready = "";
  syncSlide();
  controls.hidden = false;
  thumbnailStrip.hidden = false;
}

setupGallery();
