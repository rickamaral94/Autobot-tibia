package com.amaral.autobotalbion.core;

/** Tracks panel appearance separately from reading its contents. */
public final class InspectionTask {
    public static final long START_TIMEOUT_MS = 60_000;
    public static final long PANEL_TIMEOUT_MS = 8_000;
    public static final long LOAD_TIMEOUT_MS = 15_000;

    public enum State { WAITING, PENDING, SENT, PANEL_OPEN, COMPLETE, FAILED }
    public enum Failure { NONE, TARGET_TIMEOUT, GESTURE_REJECTED, PANEL_TIMEOUT, LOAD_TIMEOUT }

    private final long started;
    private State state = State.WAITING;
    private Failure failure = Failure.NONE;
    private long sentAt = -1;
    private long panelAt = -1;

    public InspectionTask(long now) {
        started = now;
    }

    public synchronized State observe(boolean panel, boolean load, long capturedAt) {
        if (state == State.COMPLETE || state == State.FAILED) return state;
        if (sentAt >= 0 && capturedAt <= sentAt) return state;
        if (state == State.SENT && capturedAt - sentAt > PANEL_TIMEOUT_MS) {
            return fail(Failure.PANEL_TIMEOUT);
        }
        if ((state == State.WAITING || state == State.PENDING) && capturedAt - started > START_TIMEOUT_MS) {
            return fail(Failure.TARGET_TIMEOUT);
        }
        if (panel && panelAt < 0) {
            panelAt = capturedAt;
            state = State.PANEL_OPEN;
        }
        if (state == State.PANEL_OPEN) {
            if (capturedAt - panelAt > LOAD_TIMEOUT_MS) return fail(Failure.LOAD_TIMEOUT);
            if (panel && load) state = State.COMPLETE;
        }
        return state;
    }

    public synchronized boolean offer() {
        if (state != State.WAITING) return false;
        state = State.PENDING;
        return true;
    }

    public synchronized void changed() {
        if (state == State.PENDING) state = State.WAITING;
    }

    public synchronized void dispatched(boolean accepted, long now) {
        if (state != State.PENDING) return;
        if (!accepted) {
            fail(Failure.GESTURE_REJECTED);
            return;
        }
        sentAt = now;
        state = State.SENT;
    }

    private State fail(Failure reason) {
        failure = reason;
        state = State.FAILED;
        return state;
    }

    public synchronized State state() { return state; }
    public synchronized Failure failure() { return failure; }
    public synchronized long sentAt() { return sentAt; }
    public synchronized long panelAt() { return panelAt; }
}
