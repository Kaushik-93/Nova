/** Starting points for each demo source. Anything else connected gets a generic one. */
export const SUGGESTIONS: Record<string, { title: string; prompt: string }[]> = {
  "demo-rental": [{
    title: "Rental performance by tenant",
    prompt: "Create a rental performance dashboard for the last 12 months covering revenue, rental agreements, the vehicle fleet and vehicle damages. I want to filter the whole dashboard by tenant name.",
  }, {
    title: "Vehicle damage and repair costs",
    prompt: "Show vehicle damage over the last 12 months: incidents, repair costs and what insurance recovered, with severity and damage type. I want to filter by tenant name.",
  }, {
    title: "Bookings and cash collected",
    prompt: "Show reservations, how many became rentals, and the money actually collected for the last 12 months, by month and booking channel. I want to filter by tenant name.",
  }],
};
