fetch("data.json")
  .then((response) => response.json())
  .then((result) => {
    const meta = document.getElementById("meta");
    const rows = document.getElementById("rows");
    const footer = document.getElementById("footer");
    const date = result.recorded_at || "recorded date";
    const labels = result.destinations.map((item) => item.label || item.query);
    const metaText = `${date} · ${result.query.location} · sources: ${result.sources.join(", ")} · live requests: ${result.request_count}`;
    meta.textContent = metaText;
    footer.textContent = `Attribution: ${result.attributions.join(" | ")}`;
    for (const item of result.ranked) {
      const listing = item.listing;
      const commuteText = item.commutes.map((entry, index) => {
        const value = entry.commute ? `${Math.round(entry.commute.duration_seconds / 6) / 10} min` : "?";
        return `${labels[index]}: ${value}`;
      }).join(" | ");
      const rent = listing.rent.amount == null
        ? "?"
        : `${listing.rent.currency || "?"} ${listing.rent.amount.toLocaleString()}/${listing.rent.period}`;
      const rooms = listing.bedrooms == null ? "?" : listing.bedrooms;
      const totalRooms = listing.rooms_total == null ? "?" : listing.rooms_total;
      const area = listing.area_sqm == null
        ? "?"
        : `${Math.round(listing.area_sqm / 0.09290304).toLocaleString()} sqft (${listing.area_sqm} sqm)`;
      const row = document.createElement("tr");
      row.innerHTML = `
        <td class="num">${item.rank}</td>
        <td class="num">${item.score_minutes == null ? "?" : item.score_minutes.toFixed(1) + " min"}</td>
        <td>${commuteText}</td>
        <td>${rent}</td>
        <td>${rooms} / ${totalRooms}</td>
        <td>${area}</td>
        <td><a href="${listing.url}">${listing.address.display}</a></td>
        <td>${item.commutes.map((entry) => entry.commute ? entry.commute.summary : "?").join(" | ")}</td>`;
      rows.appendChild(row);
    }
  });
