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
    private boolean testSent=false,testPending=false,testConfirmed=false;
    public boolean accept(Bitmap bitmap,long captured,long token,int epoch){
        if(!busy.compareAndSet(false,true))return false;
        Session s=Session.INSTANCE;
        if(black(bitmap)){s.update("Captura preta","O conteúdo não está disponível nesta captura. Nenhum gesto será enviado.");finish(bitmap);return true;}
        com.google.android.gms.tasks.Task<Text> recognition;
        try{recognition=recognizer.process(InputImage.fromBitmap(bitmap,0));}
        catch(RuntimeException error){if(s.active && token==s.token)s.update("Falha de OCR",error.toString());finish(bitmap);return true;}
        recognition.addOnSuccessListener(text->{
            if(!s.active || token!=s.token || epoch!=s.epoch)return;
            s.frames++;
            String raw=text.getText();String normal=Evidence.normal(raw);
            Double health=Evidence.labeledHealth(raw),load=Evidence.labeledPercent(raw,"carga|peso|load|weight");
            DecisionEngine.Plan plan=s.engine.decide(new DecisionEngine.State(health,load,null,false,false,false,false,false));
            try{s.report.observation(new JSONObject().put("health",health==null?JSONObject.NULL:health).put("load",load==null?JSONObject.NULL:load)
                .put("zone",knowledge.zone(raw)==null?JSONObject.NULL:knowledge.zone(raw)).put("catalogue_items",knowledge.itemCount).put("catalogue_zones",knowledge.zoneCount).put("goal",plan.goal().name()).put("reason",plan.reason()).put("ocr",raw.substring(0,Math.min(3000,raw.length()))).put("frame_epoch",epoch).put("ocr_ms",SystemClock.elapsedRealtime()-captured));}catch(JSONException e){s.report.event("json_error",e.toString());}
            if(SystemClock.elapsedRealtime()-lastFrameSave>10000 || s.frames==1){s.report.frame(bitmap);lastFrameSave=SystemClock.elapsedRealtime();}
            if(s.diagnostic){
                if(normal.contains("toque confirmado") && testSent && !testConfirmed){testConfirmed=true;s.confirmed++;s.report.event("test_result","Toque confirmado por OCR de um quadro posterior.");s.update("Teste confirmado","Captura → OCR → gesto → resultado observado. Isto não valida o Albion.");s.report.frame(bitmap);return;}
                if(!testSent && !testPending){
                    for(Text.TextBlock block:text.getTextBlocks())for(Text.Line line:block.getLines()){
                        if(Evidence.normal(line.getText()).equals("alvo de teste")){
                            Rect box=line.getBoundingBox();AlbionAccessibilityService control=AlbionAccessibilityService.connected;
                            if(box!=null && control!=null){testPending=true;s.update("Testando gesto","Alvo identificado por OCR; aguardando retorno visual.");
                                control.tap(box.exactCenterX(),box.exactCenterY(),bitmap.getWidth(),bitmap.getHeight(),captured,token,epoch,accepted->{testPending=false;if(s.active && token==s.token){testSent=accepted;if(!accepted)s.update("Renovando evidência","Gesto não foi enviado; aguardar um quadro novo.");}},()->s.report.event("gesture_completed","Sistema concluiu o gesto; confirmar na imagem."));}
                        }
                    }
                }
            }else{
                s.update("Plano: "+plan.goal().name(),plan.reason()+" Executor mobile de coleta/caça/venda ainda não validado; sem toques no jogo.");
            }
        }).addOnFailureListener(error->{if(s.active && token==s.token)s.update("Falha de OCR",error.getMessage()==null?error.toString():error.getMessage());})
          .addOnCompleteListener(task->finish(bitmap));
        return true;
    }
    private void finish(Bitmap bitmap){bitmap.recycle();busy.set(false);}
    private boolean black(Bitmap bitmap){int dark=0,total=0;for(int y=0;y<bitmap.getHeight();y+=Math.max(1,bitmap.getHeight()/40))for(int x=0;x<bitmap.getWidth();x+=Math.max(1,bitmap.getWidth()/40)){int p=bitmap.getPixel(x,y);if(((p>>16)&255)<10&&((p>>8)&255)<10&&(p&255)<10)dark++;total++;}return dark>total*.995;}
    @Override public void close(){recognizer.close();}
}
