package com.amaral.autobotalbion;

import android.accessibilityservice.*;
import android.graphics.*;
import android.os.*;
import android.view.*;
import android.view.accessibility.*;
import android.widget.*;
import com.amaral.autobotalbion.core.TouchGate;
import java.util.concurrent.atomic.AtomicBoolean;

public final class AlbionAccessibilityService extends AccessibilityService {
    public static volatile AlbionAccessibilityService connected;
    private final AtomicBoolean inFlight=new AtomicBoolean();
    private View overlay;
    private TextView overlayLabel;
    private final Handler main=new Handler(Looper.getMainLooper());
    private final Runnable refresh=this::refreshOverlay;
    @Override public void onServiceConnected(){connected=this;Session.INSTANCE.add(refresh);refreshOverlay();Session.INSTANCE.update("Acessibilidade conectada","Captura e teste de gestos disponíveis.");}
    @Override public void onAccessibilityEvent(AccessibilityEvent event){
        if(event.getEventType()==AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED && event.getClassName()!=null && event.getClassName().toString().startsWith(getPackageName()))Session.INSTANCE.activity=event.getClassName().toString();
        foregroundBounds();
    }
    public Rect foregroundBounds(){
        Session s=Session.INSTANCE;AccessibilityNodeInfo root=getRootInActiveWindow();
        if(root==null){s.foreground="";return null;}
        Rect bounds=new Rect();root.getBoundsInScreen(bounds);s.foreground=root.getPackageName()==null?"":root.getPackageName().toString();root.recycle();return bounds;
    }
    public void tap(float bx,float by,int bitmapWidth,int bitmapHeight,long captured,long token,int epoch,java.util.function.Consumer<Boolean> onStarted,Runnable completed){
        dispatch(false,bx,by,bitmapWidth,bitmapHeight,captured,token,epoch,onStarted,completed);
    }
    public void tapInventory(float bx,float by,int bitmapWidth,int bitmapHeight,long captured,long token,int epoch,java.util.function.Consumer<Boolean> onStarted,Runnable completed){
        dispatch(true,bx,by,bitmapWidth,bitmapHeight,captured,token,epoch,onStarted,completed);
    }
    private void dispatch(boolean inspection,float bx,float by,int bitmapWidth,int bitmapHeight,long captured,long token,int epoch,java.util.function.Consumer<Boolean> onStarted,Runnable completed){
        main.post(()->{
            Session s=Session.INSTANCE;Rect bounds=foregroundBounds();
            boolean permitted=inspection?s.confirmed==0 && SystemClock.elapsedRealtime()<=s.inspectionDeadline && TouchGate.permitInventory(s.inspection,s.gestures,s.active,s.diagnostic,s.foreground,s.activity,SystemClock.elapsedRealtime(),captured,epoch,s.epoch,inFlight.get()):TouchGate.permit(s.active,s.diagnostic,s.foreground,s.activity,SystemClock.elapsedRealtime(),captured,epoch,s.epoch,inFlight.get());
            if(bounds==null || token!=s.token || !permitted){
                if(s.report!=null)s.report.event("gesture_blocked","age_ms="+(SystemClock.elapsedRealtime()-captured)+" active="+s.active+" token="+(token==s.token)+" epoch="+epoch+"/"+s.epoch+" foreground="+s.foreground+" activity="+s.activity+" bounds="+bounds+" in_flight="+inFlight.get());
                onStarted.accept(false);return;
            }
            android.util.DisplayMetrics metrics=new android.util.DisplayMetrics();getSystemService(WindowManager.class).getDefaultDisplay().getRealMetrics(metrics);
            float ratio=(float)bitmapWidth/bitmapHeight,screen=(float)metrics.widthPixels/metrics.heightPixels,app=(float)bounds.width()/Math.max(1,bounds.height());
            float x,y;
            if (inspection && (Math.abs(ratio-screen) >= .01 || bounds.left > metrics.widthPixels * .03
                    || bounds.top > metrics.heightPixels * .03 || bounds.right < metrics.widthPixels * .97
                    || bounds.bottom < metrics.heightPixels * .97)) {
                if (s.report != null) s.report.event("gesture_blocked", "inventory_viewport; window=" + bounds
                        + "; display=" + metrics.widthPixels + "x" + metrics.heightPixels
                        + "; capture=" + bitmapWidth + "x" + bitmapHeight);
                onStarted.accept(false);
                return;
            }
            if(Math.abs(ratio-screen)<.025){x=bx*metrics.widthPixels/bitmapWidth;y=by*metrics.heightPixels/bitmapHeight;}
            else if(Math.abs(ratio-app)<.025){x=bounds.left+bx*bounds.width()/bitmapWidth;y=bounds.top+by*bounds.height()/bitmapHeight;}
            else{s.update("Geometria incerta","Proporção da captura não corresponde à tela/janela; nenhum gesto enviado.");onStarted.accept(false);return;}
            if(x<bounds.left+4 || x>=bounds.right-4 || y<bounds.top+4 || y>=bounds.bottom-4){if(s.report!=null)s.report.event("gesture_blocked","outside_bounds x="+x+" y="+y+" bounds="+bounds);onStarted.accept(false);return;}
            Path path=new Path();path.moveTo(x,y);GestureDescription gesture=new GestureDescription.Builder().addStroke(new GestureDescription.StrokeDescription(path,0,80)).build();
            if(!inFlight.compareAndSet(false,true)){onStarted.accept(false);return;}
            boolean accepted=dispatchGesture(gesture,new GestureResultCallback(){
                @Override public void onCompleted(GestureDescription g){inFlight.set(false);if(s.active && token==s.token)completed.run();}
                @Override public void onCancelled(GestureDescription g){inFlight.set(false);if(s.report!=null)s.report.event("gesture_cancelled","Gesto interrompido; não repetir automaticamente.");}
            },main);
            onStarted.accept(accepted);
            if(accepted){s.gestures++;if(s.report!=null)s.report.event("gesture_sent",inspection?"Marcado=" + bx + "," + by + "; toque=" + x + "," + y + "; janela=" + bounds + "; display=" + metrics.widthPixels + "x" + metrics.heightPixels:"Gesto de teste enviado; resultado ainda não confirmado.");}else{inFlight.set(false);if(s.report!=null)s.report.event("gesture_blocked","dispatchGesture rejected by Android");}
        });
    }
    private void refreshOverlay(){
        Session s=Session.INSTANCE;WindowManager wm=getSystemService(WindowManager.class);
        if(!s.active){if(overlay!=null){wm.removeView(overlay);overlay=null;overlayLabel=null;}return;}
        if(overlay==null){
            LinearLayout row=new LinearLayout(this);row.setPadding(12,4,12,4);row.setBackgroundColor(0xee152e24);
            overlayLabel=new TextView(this);overlayLabel.setTextColor(Color.WHITE);overlayLabel.setText("Autobot · captura local");row.addView(overlayLabel);
            Button stop=new Button(this);stop.setText("PARAR");stop.setOnClickListener(v->{s.stop("Parada pelo botão flutuante.");startService(new android.content.Intent(this,CaptureService.class).setAction(CaptureService.STOP));});row.addView(stop);overlay=row;
            WindowManager.LayoutParams p=new WindowManager.LayoutParams(WindowManager.LayoutParams.WRAP_CONTENT,WindowManager.LayoutParams.WRAP_CONTENT,WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE|WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN,PixelFormat.TRANSLUCENT);p.gravity=Gravity.TOP|Gravity.CENTER_HORIZONTAL;p.y=40;wm.addView(overlay,p);
        }
        if (overlayLabel != null) {
            Session.ReturnHint hint = s.returnHint;
            String label = hint == null ? (s.inspection ? s.status : "Autobot · captura local") : hint.nextStep();
            overlayLabel.setText(label);
        }
    }
    @Override public void onInterrupt(){Session.INSTANCE.stop("Serviço de acessibilidade interrompido.");stopService(new android.content.Intent(this,CaptureService.class));}
    @Override public void onDestroy(){Session.INSTANCE.remove(refresh);Session.INSTANCE.stop("Acessibilidade desconectada.");stopService(new android.content.Intent(this,CaptureService.class));if(overlay!=null){getSystemService(WindowManager.class).removeView(overlay);overlay=null;}if(connected==this)connected=null;super.onDestroy();}
}
