package com.amaral.autobotalbion.core;

import org.junit.Test;
import static org.junit.Assert.*;

public final class RouteEvidenceTest {
    @Test public void carriesZoneAcrossTheInventoryOcclusion() {
        RouteEvidence route = new RouteEvidence();
        route.observe(1, 100, "Yew Wood", false, null);
        RouteEvidence.Reading panel = route.observe(1, 1_100, null, true, 243d);
        assertEquals("Yew Wood", panel.zone());
        assertEquals(Long.valueOf(1000), panel.zoneAgeMs());
        assertEquals(Double.valueOf(243), panel.load());
        assertNull(route.observe(1, 12_101, null, true, 243d).zone());
    }

    @Test public void clearsHiddenZoneOutsideInventoryAndPreservesRecentLoadForManualTravel() {
        RouteEvidence route = new RouteEvidence();
        route.observe(1, 100, "Yew Wood", true, 243d);
        assertNull(route.observe(1, 110, null, false, null).zone());
        RouteEvidence.Reading city = route.observe(1, 1_000, "Lymhurst", false, null);
        assertEquals("Lymhurst", city.zone());
        assertEquals(Double.valueOf(243), city.load());
        assertEquals(Long.valueOf(900), city.loadAgeMs());
        assertNull(route.observe(1, 60_101, "Lymhurst", false, null).load());
    }

    @Test public void newCaptureGeometryCannotInheritThePreviousScene() {
        RouteEvidence route = new RouteEvidence();
        route.observe(1, 100, "Yew Wood", true, 243d);
        RouteEvidence.Reading newScene = route.observe(2, 200, null, true, null);
        assertNull(newScene.zone());
        assertNull(newScene.load());
    }
}
