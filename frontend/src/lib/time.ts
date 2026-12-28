const localDateTimePattern =
  /^(\d{4}-\d{2}-\d{2})[T ]([01]\d|2[0-3]):([0-5]\d)(?::[0-5]\d(?:\.\d+)?)?$/;
const localTimePattern = /^([01]\d|2[0-3]):([0-5]\d)(?::[0-5]\d(?:\.\d+)?)?$/;

function requiredTimezone(timezone: string): string {
  const cleaned = timezone.trim();
  if (!cleaned) throw new RangeError("A local time must include its IANA timezone name.");
  try {
    new Intl.DateTimeFormat("en", { timeZone: cleaned });
  } catch {
    throw new RangeError(`Invalid IANA timezone name: ${cleaned}`);
  }
  return cleaned;
}

/** Preserves the backend's naive local date and clock fields without timezone conversion. */
export function formatLocalDateTime(
  localDateTime: string,
  timezone: string,
  showTimezone = true,
): string {
  const match = localDateTimePattern.exec(localDateTime);
  if (!match)
    throw new RangeError("Expected a naive local date-time without an offset or Z suffix.");
  const zone = requiredTimezone(timezone);
  return `${match[1]} ${match[2]}:${match[3]}${showTimezone ? ` (${zone})` : ""}`;
}

/** Preserves an activity's HH:MM wall-clock value and labels its DayPlan timezone. */
export function formatLocalTime(localTime: string, timezone: string, showTimezone = true): string {
  const match = localTimePattern.exec(localTime);
  if (!match)
    throw new RangeError("Expected a local HH:MM activity time without a timezone suffix.");
  const zone = requiredTimezone(timezone);
  return `${match[1]}:${match[2]}${showTimezone ? ` (${zone})` : ""}`;
}
