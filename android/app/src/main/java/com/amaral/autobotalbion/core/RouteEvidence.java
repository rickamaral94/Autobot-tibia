package com.amaral.autobotalbion.core;

/** Recent context for advice. It is never used as evidence of a new action. */
public final class RouteEvidence {
    private static final long COVERED_ZONE_MS = 12_000;
    private static final long LAST_LOAD_MS = 60_000;

    public record Reading(String zone, Long zoneAgeMs, Double load, Long loadAgeMs) {}
    private int epoch = -1;
    private String zone;
    private Double load;
    private long zoneAt, loadAt;

    public Reading observe(int epoch, long now, String visibleZone, boolean panelOpen, Double visibleLoad) {
        if (this.epoch != epoch) {
            this.epoch = epoch;
            zone = null;
            load = null;
        }
        if (visibleZone != null) {
            zone = visibleZone;
            zoneAt = now;
        } else if (!panelOpen || zone == null || now < zoneAt || now - zoneAt > COVERED_ZONE_MS) {
            zone = null;
        }

        if (visibleLoad != null) {
            load = visibleLoad;
            loadAt = now;
        } else if (load == null || now < loadAt || now - loadAt > LAST_LOAD_MS) {
            load = null;
        }

        return new Reading(zone, zone == null ? null : now - zoneAt,
                load, load == null ? null : now - loadAt);
    }
}
