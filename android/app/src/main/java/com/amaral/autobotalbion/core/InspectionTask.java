package com.amaral.autobotalbion.core;
/** One read-only menu-opening attempt; never retries an accepted gesture. */
public final class InspectionTask {
    public enum State { WAITING, PENDING, SENT, COMPLETE, FAILED }
    private State state=State.WAITING;private final long started;
    public InspectionTask(long now){started=now;}
    public synchronized State observe(boolean inventoryWithLoad,long now){
        if(state==State.COMPLETE || state==State.FAILED)return state;
        if(now-started>60000){state=State.FAILED;return state;}
        if(inventoryWithLoad)state=State.COMPLETE;
        return state;
    }
    public synchronized boolean offer(){if(state!=State.WAITING)return false;state=State.PENDING;return true;}
    public synchronized void changed(){if(state==State.PENDING)state=State.WAITING;}
    public synchronized void dispatched(boolean accepted){if(state==State.PENDING)state=accepted?State.SENT:State.FAILED;}
    public synchronized State state(){return state;}
}
