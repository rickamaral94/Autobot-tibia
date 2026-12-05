package com.amaral.autobotalbion.core;

/** A base de captura não certifica um executor móvel para o jogo. */
public final class TouchGate {
    public static final String ALBION_PACKAGE="com.albiononline";
    public static final String OWN_PACKAGE="com.amaral.autobotalbion";
    public static final boolean GAME_EXECUTOR_VALIDATED=false;
    public static boolean permitInventory(boolean requested,int gestures,boolean active,boolean diagnostic,String foreground,String activity,long now,long captured,int frameEpoch,int currentEpoch,boolean inFlight){
        if(!requested || gestures!=0 || !active || inFlight || now<captured || now-captured>1500 || frameEpoch!=currentEpoch)return false;
        return diagnostic?OWN_PACKAGE.equals(foreground) && activity.endsWith(".DiagnosticActivity"):ALBION_PACKAGE.equals(foreground);
    }
    public static boolean permit(boolean active, boolean diagnostic, String foreground, String activity,
                                 long now, long captured, int frameEpoch, int currentEpoch, boolean inFlight) {
        if (!active || inFlight || now<captured || now-captured>1500 || frameEpoch!=currentEpoch) return false;
        if (diagnostic) return OWN_PACKAGE.equals(foreground) && activity.endsWith(".DiagnosticActivity");
        return GAME_EXECUTOR_VALIDATED && ALBION_PACKAGE.equals(foreground);
    }
}
