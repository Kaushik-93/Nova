/** Questions to start from, keyed by source (the ClickHouse database). */
export const QUESTIONS: Record<string, string[]> = {
  rental: [
    "How many rentals did each vehicle class have in the last 12 months?",
    "Show monthly rentals over the last 12 months",
    "What share of reservations were cancelled or no-shows last quarter?",
  ],
};
