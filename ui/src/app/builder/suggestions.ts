/** Starting points for the demo rental database, keyed by source (the ClickHouse database). */
export const SUGGESTIONS: Record<string, { title: string; prompt: string }[]> = {
  rental: [{
    title: "Rental performance",
    prompt: "Create a rental performance dashboard for the last 12 months covering revenue, rental agreements, the vehicle fleet and vehicle damages.",
  }, {
    title: "Vehicle damage and repair costs",
    prompt: "Show vehicle damage over the last 12 months: incidents, repair costs and what insurance recovered, with severity and damage type.",
  }, {
    title: "Bookings and cash collected",
    prompt: "Show reservations, how many became rentals, and the money actually collected for the last 12 months, by month and booking channel.",
  }],
};
