package com.amaral.autobotalbion.core;

import java.util.function.IntBinaryOperator;
import org.junit.Test;
import static org.junit.Assert.*;

public final class InventoryCalibrationTest {
    private static final int WIDTH = 1280, HEIGHT = 720, X = 1222, Y = 230;

    private static int inventory(int x, int y) {
        return Math.abs(x - X) < 5 && Math.abs(y - Y) < 9 ? 0xe6bd61 : 0x2d394a;
    }

    @Test public void returnsOnlyTheSavedPointAfterSmallColorChanges() {
        InventoryCalibration calibration = InventoryCalibration.mark(WIDTH, HEIGHT, X, Y,
                InventoryCalibrationTest::inventory);
        assertNotNull(calibration);
        InventoryCalibration stored = InventoryCalibration.decode(calibration.encode());
        assertNotNull(stored);
        assertEquals(new InventoryCalibration.Point(X, Y), stored.match(WIDTH, HEIGHT,
                (x, y) -> inventory(x, y) + 0x030303));
    }

    @Test public void ignoresLookalikeElsewhereAndRefusesLayoutChange() {
        InventoryCalibration calibration = InventoryCalibration.mark(WIDTH, HEIGHT, X, Y,
                InventoryCalibrationTest::inventory);
        IntBinaryOperator moved = (x, y) -> inventory(x, y + 191);
        assertNull(calibration.match(WIDTH, HEIGHT, moved));
        assertNull(calibration.match(1024, 576, InventoryCalibrationTest::inventory));
    }

    @Test public void rejectsBlankReferenceAndCorruptStorage() {
        assertNull(InventoryCalibration.mark(WIDTH, HEIGHT, X, Y, (x, y) -> 0x101010));
        assertNull(InventoryCalibration.mark(WIDTH, HEIGHT, 0, 0, InventoryCalibrationTest::inventory));
        assertNull(InventoryCalibration.decode("1,1280,720,1222,230"));
    }
}
