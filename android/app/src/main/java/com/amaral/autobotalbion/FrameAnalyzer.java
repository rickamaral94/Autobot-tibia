package com.amaral.autobotalbion;

import android.graphics.Bitmap;
import android.graphics.Rect;
import android.os.SystemClock;
import com.google.mlkit.vision.common.InputImage;
import com.google.mlkit.vision.text.*;
import com.google.mlkit.vision.text.latin.TextRecognizerOptions;
import com.amaral.autobotalbion.core.*;
import org.json.*;
import java.util.concurrent.atomic.AtomicBoolean;

public final class FrameAnalyzer implements AutoCloseable {
    private final KnowledgeStore knowledge;
    private final TextRecognizer recognizer;
    public FrameAnalyzer(android.content.Context context) throws java.io.IOException,JSONException { knowledge=new KnowledgeStore(context);recognizer=TextRecognition.getClient(TextRecognizerOptions.DEFAULT_OPTIONS); }
    private final AtomicBoolean busy=new AtomicBoolean();
    private long lastFrameSave=0;
    private volatile boolean testSent=false,testPending=false,testConfirmed=false;
    private volatile long testSentAt=Long.MAX_VALUE;
    private volatile DiagnosticTarget target;
    private static final class DiagnosticTarget {
        final Rect box;final int width,height;final int[] pixels;final long token,created;final int epoch;
        DiagnosticTarget(Bitmap bitmap,Rect bounds,long token,int epoch){
            box=new Rect(bounds);box.inset(-4,-4);box.intersect(0,0,bitmap.getWidth(),bitmap.getHeight());
            width=bitmap.getWidth();height=bitmap.getHeight();this.token=token;this.epoch=epoch;created=SystemClock.elapsedRealtime();
            pixels=new int[box.width()*box.height()];bitmap.getPixels(pixels,0,box.width(),box.left,box.top,box.width(),box.height());
        }
        boolean matches(Bitmap bitmap){
            if(bitmap.getWidth()!=width || bitmap.getHeight()!=height)return false;
            int[] actual=new int[pixels.length];bitmap.getPixels(actual,0,box.width(),box.left,box.top,box.width(),box.height());
            return PixelMatch.same(pixels,actual);
        }
    }
    // OCR locates the diagnostic target. A later captured frame must still contain
    // its pixels before the existing 1500 ms gesture guard can authorize a touch.
    private boolean revalidateTarget(Bitmap bitmap,long captured,long token,int epoch){
        DiagnosticTarget pending=target;Session s=Session.INSTANCE;
        if(pending==null)return false;
        target=null;
        if(!s.active || !s.diagnostic || pending.token!=token || pending.epoch!=epoch || token!=s.token || epoch!=s.epoch || SystemClock.elapsedRealtime()-pending.created>5000)return false;
        if(!pending.matches(bitmap)){s.report.event("target_changed","Alvo mudou entre o OCR e o quadro atual; reconhecer novamente.");return false;}
        AlbionAccessibilityService control=AlbionAccessibilityService.connected;if(control==null || testSent || testPending)return false;
        testPending=true;s.report.event("target_revalidated","Alvo do diagnóstico confirmado em um quadro posterior; gesto ainda sujeito aos controles de sessão, janela e idade.");
        control.tap(pending.box.exactCenterX(),pending.box.exactCenterY(),bitmap.getWidth(),bitmap.getHeight(),captured,token,epoch,accepted->{
            testPending=false;if(s.active && token==s.token){if(accepted){testSentAt=SystemClock.elapsedRealtime();testSent=true;s.update("Conferindo resultado","Toque enviado; aguardando confirmação visual em um novo quadro.");}else s.update("Renovando evidência","Gesto não foi enviado; aguardar um quadro novo.");}
        },()->s.report.event("gesture_completed","Sistema concluiu o gesto; confirmar na imagem."));
        bitmap.recycle();return true;
    }
    public boolean accept(Bitmap bitmap,long captured,long token,int epoch){
        if(revalidateTarget(bitmap,captured,token,epoch))return true;
        if(!busy.compareAndSet(false,true))return false;
        Session s=Session.INSTANCE;
        if(black(bitmap)){s.update("Captura preta","O conteúdo não está disponível nesta captura. Nenhum gesto será enviado.");finish(bitmap);return true;}
        com.google.android.gms.tasks.Task<Text> recognition;
        try{recognition=recognizer.process(InputImage.fromBitmap(bitmap,0));}
        catch(RuntimeException error){if(s.active && token==s.token)s.update("Falha de OCR",error.toString());finish(bitmap);return true;}
        recognition.addOnSuccessListener(text->{
            if(!s.active || token!=s.token || epoch!=s.epoch)return;
            s.frames++;
            String raw=text.getText();
            HudHealth.Reading hud=s.diagnostic?null:HudReader.health(bitmap,text);
            Double health=null;
            if(s.diagnostic)health=Evidence.labeledHealth(raw);else if(hud!=null)health=hud.percent();
            // In-game chat can also contain percentages. Cargo needs an inventory
            // reader and must remain unknown until that screen is supported.
            Double load=s.diagnostic?Evidence.labeledPercent(raw,"carga|peso|load|weight"):null;
            DecisionEngine.Plan plan=s.engine.decide(new DecisionEngine.State(health,load,null,false,false,false,false,false));
            try{s.report.observation(new JSONObject().put("health",health==null?JSONObject.NULL:health).put("load",load==null?JSONObject.NULL:load)
                .put("health_source",s.diagnostic?"diagnostic_label":hud==null?"unavailable":"albion_hud_red_blue")
                .put("hud",hud==null?JSONObject.NULL:new JSONObject().put("current",hud.current()).put("maximum",hud.maximum()).put("left",hud.left()).put("top",hud.top()).put("right",hud.right()).put("bottom",hud.bottom()).put("red_ratio",hud.red()).put("blue_ratio",hud.blue()))
                .put("load_source",s.diagnostic?"diagnostic_label":"inventory_reader_pending")
                .put("zone",knowledge.zone(raw)==null?JSONObject.NULL:knowledge.zone(raw)).put("catalogue_items",knowledge.itemCount).put("catalogue_zones",knowledge.zoneCount).put("goal",plan.goal().name()).put("reason",plan.reason()).put("ocr",raw.substring(0,Math.min(3000,raw.length()))).put("frame_epoch",epoch).put("ocr_ms",SystemClock.elapsedRealtime()-captured).put("capture_width",bitmap.getWidth()).put("capture_height",bitmap.getHeight()));}catch(JSONException e){s.report.event("json_error",e.toString());}
            if(SystemClock.elapsedRealtime()-lastFrameSave>10000 || s.frames==1){s.report.frame(bitmap);lastFrameSave=SystemClock.elapsedRealtime();}
            if(s.diagnostic){
                if(Evidence.diagnosticConfirmation(raw) && testSent && captured>testSentAt && !testConfirmed){testConfirmed=true;s.confirmed++;s.report.event("test_result","Toque confirmado por OCR de um quadro posterior.");s.update("Teste confirmado","Captura → OCR → gesto → resultado observado. Isto não valida o Albion.");s.report.frame(bitmap);return;}
                if(!testSent && !testPending){
                    for(Text.TextBlock block:text.getTextBlocks())for(Text.Line line:block.getLines()){
                        if(Evidence.normal(line.getText()).equals("alvo de teste")){
                            Rect box=line.getBoundingBox();
                            if(box!=null && box.width()>0 && box.height()>0 && box.left>=0 && box.top>=0 && box.right<=bitmap.getWidth() && box.bottom<=bitmap.getHeight() && (long)box.width()*box.height()<262144){
                                target=new DiagnosticTarget(bitmap,box,token,epoch);
                                s.update("Validando alvo atual","OCR concluiu; confirmar o alvo em um quadro novo antes de tocar.");
                            }
                        }
                    }
                }
            }else{
                s.update("Plano: "+plan.goal().name(),(health==null?"Vida não reconhecida. ":String.format(java.util.Locale.ROOT,"Vida %.0f%%. ",health))+plan.reason()+" Executor mobile de coleta/caça/venda ainda não validado; sem toques no jogo.");
            }
        }).addOnFailureListener(error->{if(s.active && token==s.token)s.update("Falha de OCR",error.getMessage()==null?error.toString():error.getMessage());})
          .addOnCompleteListener(task->finish(bitmap));
        return true;
    }
    private void finish(Bitmap bitmap){bitmap.recycle();busy.set(false);}
    private boolean black(Bitmap bitmap){int dark=0,total=0;for(int y=0;y<bitmap.getHeight();y+=Math.max(1,bitmap.getHeight()/40))for(int x=0;x<bitmap.getWidth();x+=Math.max(1,bitmap.getWidth()/40)){int p=bitmap.getPixel(x,y);if(((p>>16)&255)<10&&((p>>8)&255)<10&&(p&255)<10)dark++;total++;}return dark>total*.995;}
    @Override public void close(){recognizer.close();}
}
