(() => {
  const input = document.querySelector("#profile-search");
  const rows = Array.from(document.querySelectorAll("#profile-table tbody tr"));
  const count = document.querySelector("#profile-count");
  const empty = document.querySelector("#no-results");

  if (!input || !count || !empty) return;

  input.addEventListener("input", () => {
    const query = input.value.trim().toLocaleLowerCase();
    let visible = 0;

    rows.forEach((row) => {
      const matches = !query || row.textContent.toLocaleLowerCase().includes(query);
      row.hidden = !matches;
      if (matches) visible += 1;
    });

    count.textContent = `Showing ${visible} ${visible === 1 ? "profile" : "profiles"}`;
    empty.hidden = visible !== 0;
  });
})();
