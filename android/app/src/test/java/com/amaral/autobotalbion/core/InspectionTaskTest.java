package com.amaral.autobotalbion.core;
import org.junit.Test;
import static org.junit.Assert.*;
public final class InspectionTaskTest {
    @Test public void acceptedGestureNeverRetries() {
        var task = new InspectionTask(0);
        assertTrue(task.offer());
        task.dispatched(true, 100);
        assertFalse(task.offer());
        assertEquals(InspectionTask.State.SENT, task.observe(false, false, 1000));
        assertEquals(InspectionTask.State.PANEL_OPEN, task.observe(true, false, 2000));
        assertEquals(InspectionTask.State.COMPLETE, task.observe(true, true, 3000));
        assertFalse(task.offer());
    }

    @Test public void changedEvidenceCanBeRecognizedAgainBeforeDispatch() {
        var task = new InspectionTask(0);
        assertTrue(task.offer());
        task.changed();
        assertTrue(task.offer());
        task.dispatched(false, 100);
        assertEquals(InspectionTask.Failure.GESTURE_REJECTED, task.failure());
        assertFalse(task.offer());
    }

    @Test public void alreadyOpenPanelNeedsNoGesture() {
        var task = new InspectionTask(0);
        assertEquals(InspectionTask.State.COMPLETE, task.observe(true, true, 1));
        assertEquals(-1, task.sentAt());
        assertFalse(task.offer());
    }

    @Test public void unknownStateTimesOut() {
        var task = new InspectionTask(0);
        assertEquals(InspectionTask.State.FAILED, task.observe(false, false, 60001));
        assertEquals(InspectionTask.Failure.TARGET_TIMEOUT, task.failure());
        assertFalse(task.offer());
    }

    @Test public void preGestureAndVeryLatePanelsCannotConfirmTheGesture() {
        var task = new InspectionTask(0);
        assertTrue(task.offer());
        task.dispatched(true, 2_100);
        assertEquals(InspectionTask.State.SENT, task.observe(true, true, 2_099));
        assertEquals(InspectionTask.State.FAILED, task.observe(true, true, 37_000));
        assertEquals(InspectionTask.Failure.PANEL_TIMEOUT, task.failure());
        assertEquals(-1, task.panelAt());
    }

    @Test public void cargoTimeoutIsSeparateFromPanelTimeout() {
        var task = new InspectionTask(0);
        assertTrue(task.offer());
        task.dispatched(true, 2_100);
        assertEquals(InspectionTask.State.PANEL_OPEN, task.observe(true, false, 3_000));
        assertEquals(InspectionTask.State.PANEL_OPEN, task.observe(true, false, 12_000));
        assertEquals(InspectionTask.State.FAILED, task.observe(true, false, 18_001));
        assertEquals(InspectionTask.Failure.LOAD_TIMEOUT, task.failure());
        assertEquals(3_000, task.panelAt());
    }
    @Test public void inspectionPermissionIsNarrowAndSingleUse(){assertTrue(TouchGate.permitInventory(true,0,true,false,TouchGate.ALBION_PACKAGE,"Game",1000,900,1,1,false));assertFalse(TouchGate.permitInventory(false,0,true,false,TouchGate.ALBION_PACKAGE,"Game",1000,900,1,1,false));assertFalse(TouchGate.permitInventory(true,1,true,false,TouchGate.ALBION_PACKAGE,"Game",1000,900,1,1,false));assertFalse(TouchGate.permitInventory(true,0,true,false,"com.android.settings","Game",1000,900,1,1,false));assertFalse(TouchGate.permitInventory(true,0,true,false,TouchGate.ALBION_PACKAGE,"Game",3000,900,1,1,false));assertFalse(TouchGate.permitInventory(true,0,false,false,TouchGate.ALBION_PACKAGE,"Game",1000,900,1,1,false));assertFalse(TouchGate.permitInventory(true,0,true,false,TouchGate.ALBION_PACKAGE,"Game",1000,900,1,2,false));assertFalse(TouchGate.permitInventory(true,0,true,false,TouchGate.ALBION_PACKAGE,"Game",1000,900,1,1,true));assertFalse(TouchGate.GAME_EXECUTOR_VALIDATED);}
}
