package com.amaral.autobotalbion;

import android.app.*;
import android.content.*;
import android.content.pm.ServiceInfo;
import android.content.res.Configuration;
import android.graphics.*;
import android.hardware.display.*;
import android.media.*;
import android.media.projection.*;
import android.os.*;
import android.util.DisplayMetrics;
import android.view.*;
import java.nio.ByteBuffer;

public final class CaptureService extends Service {
    public static final String START="start",STOP="stop";
    private MediaProjection projection;
    private VirtualDisplay display;
    private ImageReader reader;
    private HandlerThread worker;
    private Handler handler;
    private FrameAnalyzer analyzer;
    private boolean closing=false;
    private volatile int width,height;
    private int requestedWidth,requestedHeight;
    private String stableScope="";private long scopeSince=0;
    private long lastAccepted=0,lastWait=0,lastImageAt=0;
    private void captureWait(String reason,String detail){
        Session s=Session.INSTANCE;if(!s.active)return;long now=SystemClock.elapsedRealtime();
        if(now-lastWait<5000)return;lastWait=now;
        if(s.report!=null)s.report.event("capture_wait",reason+"; "+detail+"; foreground="+s.foreground+"; activity="+s.activity+"; visible="+s.contentVisible);
        s.update("Aguardando captura",detail);
    }
    private final Runnable tick=new Runnable(){public void run(){if(!closing && reader!=null){frame(reader);if(handler!=null)handler.postDelayed(this,950);}}};
    private final MediaProjection.Callback callback=new MediaProjection.Callback(){
        @Override public void onStop(){Session.INSTANCE.stop("Captura encerrada pelo Android. É necessária uma nova autorização para reiniciar.");stopSelf();}
        @Override public void onCapturedContentResize(int w,int h){if(handler!=null)handler.post(()->resize(w,h));}
        @Override public void onCapturedContentVisibilityChanged(boolean visible){if(!Session.INSTANCE.active)return;Session.INSTANCE.contentVisible=visible;if(!visible)Session.INSTANCE.update("Captura pausada","O conteúdo compartilhado não está visível. Volte ao jogo/app de teste.");}
    };
    @Override public void onCreate(){super.onCreate();getSystemService(NotificationManager.class).createNotificationChannel(new NotificationChannel("capture","Sessão Autobot",NotificationManager.IMPORTANCE_LOW));}
    @Override public int onStartCommand(Intent intent,int flags,int startId){
        if(intent==null || STOP.equals(intent.getAction())){Session.INSTANCE.stop("Sessão interrompida.");stopSelf();return START_NOT_STICKY;}
        if(projection!=null)return START_NOT_STICKY;
        PendingIntent stop=PendingIntent.getService(this,1,new Intent(this,CaptureService.class).setAction(STOP),PendingIntent.FLAG_IMMUTABLE|PendingIntent.FLAG_UPDATE_CURRENT);
        PendingIntent open=PendingIntent.getActivity(this,2,new Intent(this,MainActivity.class),PendingIntent.FLAG_IMMUTABLE|PendingIntent.FLAG_UPDATE_CURRENT);
        Notification notification=new Notification.Builder(this,"capture").setSmallIcon(R.drawable.ic_robot).setContentTitle("Autobot Albion · captura local").setContentText("Parar encerra a captura e impede novos gestos.")
            .setContentIntent(open).addAction(new Notification.Action.Builder(null,"Parar",stop).build()).setOngoing(true).build();
        startForeground(1,notification,ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION);
        try{
            Intent data=intent.getParcelableExtra("data");int result=intent.getIntExtra("result",Activity.RESULT_CANCELED);
            if(data==null || result!=Activity.RESULT_OK)throw new IllegalStateException("Autorização de captura ausente.");
            projection=getSystemService(MediaProjectionManager.class).getMediaProjection(result,data);
            if(projection==null)throw new IllegalStateException("Não foi possível iniciar a captura.");
            worker=new HandlerThread("albion-capture");worker.start();handler=new Handler(worker.getLooper());analyzer=new FrameAnalyzer(this);
            projection.registerCallback(callback,new Handler(Looper.getMainLooper()));
            DisplayMetrics metrics=metrics();width=metrics.widthPixels;height=metrics.heightPixels;
            reader=newReader(width,height);
            display=projection.createVirtualDisplay("AutobotAlbion",width,height,metrics.densityDpi,DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR,reader.getSurface(),null,handler);
            handler.post(()->{if(requestedWidth>0)resize(requestedWidth,requestedHeight);});
            lastImageAt=SystemClock.elapsedRealtime();
            handler.postDelayed(tick,1000);
            Session.INSTANCE.update("Captura iniciada","Aguardando o Albion em primeiro plano ou a tela de teste.");
        }catch(Exception e){Session.INSTANCE.stop("Falha ao iniciar captura: "+e.getMessage());stopSelf();}
        return START_NOT_STICKY;
    }
    private DisplayMetrics metrics(){DisplayMetrics m=new DisplayMetrics();getSystemService(WindowManager.class).getDefaultDisplay().getRealMetrics(m);return m;}
    private ImageReader newReader(int w,int h){ImageReader r=ImageReader.newInstance(w,h,PixelFormat.RGBA_8888,3);r.setOnImageAvailableListener(this::frame,handler);return r;}
    private void resize(int w,int h){
        if(closing || w<=0 || h<=0)return;
        if(display==null){requestedWidth=w;requestedHeight=h;return;}
        if(w==width && h==height)return;
        ImageReader old=reader;reader=newReader(w,h);width=w;height=h;Session.INSTANCE.epoch++;
        display.resize(w,h,metrics().densityDpi);display.setSurface(reader.getSurface());old.close();
        Session.INSTANCE.report.event("geometry_changed",w+"x"+h+"; decisões antigas descartadas.");
    }
    private void frame(ImageReader source){
        Image image=null;Bitmap bitmap=null;
        try{
            Session s=Session.INSTANCE;long now=SystemClock.elapsedRealtime();
            if(now-lastAccepted<900)return; // mantém o último quadro disponível para o próximo tick
            image=source.acquireLatestImage();if(image==null){if(now-lastImageAt>5000)captureWait("no_image","O Android ainda não entregou um quadro da tela compartilhada.");return;}
            lastImageAt=now;
            if(!s.active)return;if(!s.contentVisible){captureWait("hidden","O conteúdo compartilhado não está visível.");return;}
            AlbionAccessibilityService control=AlbionAccessibilityService.connected;
            if(control==null){stableScope="";captureWait("no_accessibility","Serviço de acessibilidade desconectado. Confira a permissão do Autobot.");return;}
            if(control.foregroundBounds()==null){stableScope="";captureWait("no_window","A acessibilidade não conseguiu ler a janela em primeiro plano.");return;}
            if(!s.allowedForeground()){stableScope="";captureWait("outside_scope","Volte ao Albion ou à tela de teste solicitada.");return;}
            String currentScope=s.foreground+":"+s.activity;
            if(!currentScope.equals(stableScope)){stableScope=currentScope;scopeSince=now;return;}
            if(now-scopeSince<1000)return; // descarta buffers anteriores à entrada no aplicativo autorizado
            Image.Plane plane=image.getPlanes()[0];ByteBuffer buffer=plane.getBuffer();int pixel=plane.getPixelStride(),stride=plane.getRowStride();
            if(pixel!=4)throw new IllegalStateException("Formato de captura não suportado.");
            Bitmap padded=Bitmap.createBitmap(stride/pixel,image.getHeight(),Bitmap.Config.ARGB_8888);padded.copyPixelsFromBuffer(buffer);
            bitmap=Bitmap.createBitmap(padded,0,0,image.getWidth(),image.getHeight());if(bitmap!=padded)padded.recycle();
            if(bitmap.getWidth()>1280){Bitmap scaled=Bitmap.createScaledBitmap(bitmap,1280,Math.max(1,Math.round(bitmap.getHeight()*1280f/bitmap.getWidth())),true);bitmap.recycle();bitmap=scaled;}
            lastAccepted=now;
            if(analyzer.accept(bitmap,now,s.token,s.epoch))bitmap=null;
        }catch(Exception e){if(Session.INSTANCE.active){if(Session.INSTANCE.report!=null)Session.INSTANCE.report.event("capture_error",e.toString());Session.INSTANCE.update("Captura indisponível",e.getMessage()==null?e.toString():e.getMessage());}}
        finally{if(image!=null)image.close();if(bitmap!=null)bitmap.recycle();}
    }
    @Override public void onConfigurationChanged(Configuration c){super.onConfigurationChanged(c);if(Build.VERSION.SDK_INT<34 && handler!=null){DisplayMetrics m=metrics();handler.post(()->resize(m.widthPixels,m.heightPixels));}}
    @Override public void onDestroy(){
        closing=true;if(Session.INSTANCE.active)Session.INSTANCE.stop("Captura encerrada; novos gestos bloqueados.");
        if(projection!=null){projection.unregisterCallback(callback);projection.stop();projection=null;}
        if(handler!=null)handler.removeCallbacks(tick);
        if(display!=null)display.release();if(reader!=null)reader.close();if(analyzer!=null)analyzer.close();if(worker!=null)worker.quitSafely();
        stopForeground(STOP_FOREGROUND_REMOVE);super.onDestroy();
    }
    @Override public IBinder onBind(Intent i){return null;}
}
