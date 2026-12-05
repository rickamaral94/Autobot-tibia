package com.amaral.autobotalbion;

import android.app.Activity;
import android.os.Bundle;
import android.graphics.*;
import android.view.*;

public final class DiagnosticActivity extends Activity {
    private Surface view;
    private final Runnable refresh=()->{if(view!=null)view.invalidate();};
    @Override public void onCreate(Bundle b){super.onCreate(b);getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);if(Session.INSTANCE.inspection)getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_FULLSCREEN|View.SYSTEM_UI_FLAG_HIDE_NAVIGATION|View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY);
        view=new Surface();setContentView(view);}
    @Override protected void onResume(){super.onResume();Session.INSTANCE.activity=getClass().getName();Session.INSTANCE.add(refresh);}
    @Override protected void onPause(){Session.INSTANCE.remove(refresh);super.onPause();}
    private final class Surface extends View {
        private final Paint p=new Paint(Paint.ANTI_ALIAS_FLAG);private RectF target=new RectF();private boolean touched=false;
        Surface(){super(DiagnosticActivity.this);setContentDescription("Tela sintética de diagnóstico do Autobot");}
        @Override protected void onDraw(Canvas c){
            super.onDraw(c);postInvalidateDelayed(400);
            if(Session.INSTANCE.inspection && BuildConfig.DEBUG){target=InspectionScene.button(getWidth(),getHeight());InspectionScene.draw(c,getWidth(),getHeight(),touched);return;}
            c.drawColor(Color.rgb(22,40,31));float w=getWidth(),h=getHeight();
            p.setTextSize(Math.min(w/17,42));p.setColor(Color.WHITE);c.drawText("TESTE DO AUTOBOT",w*.08f,h*.22f,p);
            c.drawText("VIDA 1000/1000",w*.08f,h*.31f,p);c.drawText("CARGA 243%",w*.08f,h*.39f,p);
            target.set(w*.18f,h*.48f,w*.82f,h*.67f);p.setColor(Color.rgb(55,95,70));c.drawRoundRect(target,18,18,p);
            p.setColor(Color.WHITE);p.setTextSize(Math.min(w/16,46));String value=touched?"TOQUE CONFIRMADO":"ALVO DE TESTE";c.drawText(value,w/2-p.measureText(value)/2,h*.59f,p);
            p.setTextSize(Math.min(w/24,28));c.drawText("Não é uma sessão real do Albion.",w*.08f,h*.80f,p);
        }
        @Override public boolean onTouchEvent(MotionEvent event){if(event.getAction()==MotionEvent.ACTION_UP && target.contains(event.getX(),event.getY())){touched=true;invalidate();performClick();return true;}return true;}
        @Override public boolean performClick(){super.performClick();return true;}
    }
}
