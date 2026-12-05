package com.amaral.autobotalbion;

import android.content.Context;
import android.os.Handler;
import android.os.Looper;
import com.amaral.autobotalbion.core.DecisionEngine;
import com.amaral.autobotalbion.core.InspectionTask;
import java.util.concurrent.CopyOnWriteArrayList;

public final class Session {
    public static final Session INSTANCE=new Session();
    public volatile boolean active=false,diagnostic=false,inspection=false,contentVisible=true;
    public volatile String foreground="",activity="",status="Pronto",detail="Base Android em validação; jogo autônomo ainda não habilitado.";
    public volatile int epoch=0,frames=0,gestures=0,confirmed=0;
    public volatile long token=0,inspectionDeadline=0;
    public volatile ReportStore report;
    public record ReturnHint(String nextStep, String summary) {}
    public volatile ReturnHint returnHint;
    public volatile DecisionEngine engine=new DecisionEngine();
    private final CopyOnWriteArrayList<Runnable> listeners=new CopyOnWriteArrayList<>();
    private final Handler main=new Handler(Looper.getMainLooper());
    public void add(Runnable r){listeners.add(r);} public void remove(Runnable r){listeners.remove(r);}
    public void update(String state,String note){status=state;detail=note;for(Runnable r:listeners)main.post(r);}
    public synchronized void begin(Context context,boolean test){begin(context,test,false);}
    public synchronized void begin(Context context,boolean test,boolean inspect){
        token++;epoch++;active=true;diagnostic=test;inspection=inspect;inspectionDeadline=inspect?android.os.SystemClock.elapsedRealtime()+InspectionTask.START_TIMEOUT_MS:0;frames=gestures=confirmed=0;contentVisible=true;engine=new DecisionEngine();
        returnHint = null;
        report=new ReportStore(context);report.event("start",inspect?"Inspeção limitada do inventário; um toque no menu, sem ações no mundo":test?"Teste na tela do próprio app":"Observação do Albion, sem executor móvel certificado");
        update("Iniciando","Aguardando quadros após a autorização de captura.");
    }
    public synchronized void stop(String reason){if(!active)return;active=false;token++;if(report!=null)report.event("stop",reason);update("Parado",reason);}
    public boolean allowedForeground(){return diagnostic?foreground.equals(getClass().getPackage().getName())&&activity.endsWith(".DiagnosticActivity"):foreground.equals(com.amaral.autobotalbion.core.TouchGate.ALBION_PACKAGE);}
}
