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
    private final InspectionTask inspectionTask=new InspectionTask(SystemClock.elapsedRealtime());
    private boolean inspectionConfirmed=false;
    private volatile boolean testSent=false,testPending=false,testConfirmed=false;
    private volatile long testSentAt=Long.MAX_VALUE;
    private volatile DiagnosticTarget target;
    private static final class Patch {
        final Rect box;final int[] pixels;
        Patch(Bitmap bitmap,Rect bounds){box=new Rect(bounds);box.inset(-4,-4);box.intersect(0,0,bitmap.getWidth(),bitmap.getHeight());pixels=new int[box.width()*box.height()];bitmap.getPixels(pixels,0,box.width(),box.left,box.top,box.width(),box.height());}
        boolean matches(Bitmap bitmap){int[] actual=new int[pixels.length];bitmap.getPixels(actual,0,box.width(),box.left,box.top,box.width(),box.height());return PixelMatch.same(pixels,actual);}
    }
    private static final class DiagnosticTarget {
        final Rect box;final Patch primary;final java.util.List<Patch> context=new java.util.ArrayList<>();final int width,height;final long token,created;final int epoch;final boolean inspection;
        DiagnosticTarget(Bitmap bitmap,Rect bounds,long token,int epoch){this(bitmap,bounds,token,epoch,false,java.util.Collections.emptyList());}
        DiagnosticTarget(Bitmap bitmap,Rect bounds,long token,int epoch,boolean inspect,java.util.List<Rect> anchors){
            primary=new Patch(bitmap,bounds);box=primary.box;width=bitmap.getWidth();height=bitmap.getHeight();this.token=token;this.epoch=epoch;inspection=inspect;created=SystemClock.elapsedRealtime();for(Rect anchor:anchors)context.add(new Patch(bitmap,anchor));
        }
        boolean matches(Bitmap bitmap){if(bitmap.getWidth()!=width || bitmap.getHeight()!=height || !primary.matches(bitmap))return false;for(Patch patch:context)if(!patch.matches(bitmap))return false;return true;}
    }
    // OCR locates the diagnostic target. A later captured frame must still contain
    // its pixels before the existing 1500 ms gesture guard can authorize a touch.
    private boolean revalidateTarget(Bitmap bitmap,long captured,long token,int epoch){
        DiagnosticTarget pending=target;Session s=Session.INSTANCE;
        if(pending==null)return false;
        target=null;
        if(pending.inspection && inspectionTask.observe(false,SystemClock.elapsedRealtime())!=InspectionTask.State.PENDING)return false;
        if(!s.active || (pending.inspection?!s.inspection:!s.diagnostic) || pending.token!=token || pending.epoch!=epoch || token!=s.token || epoch!=s.epoch || SystemClock.elapsedRealtime()-pending.created>5000){if(pending.inspection && s.active && token==s.token)inspectionTask.changed();return false;}
        if(!pending.matches(bitmap)){if(pending.inspection)inspectionTask.changed();s.report.event("target_changed","Alvo ou contexto mudou entre o OCR e o quadro atual; reconhecer novamente.");return false;}
        AlbionAccessibilityService control=AlbionAccessibilityService.connected;if(control==null || testSent || testPending)return false;
        testPending=true;s.report.event("target_revalidated",pending.inspection?"Menu, HUD e mapa confirmados em um quadro posterior.":"Alvo do diagnóstico confirmado em um quadro posterior.");
        java.util.function.Consumer<Boolean> started=accepted->{
            testPending=false;if(s.active && token==s.token){
                if(pending.inspection){inspectionTask.dispatched(accepted);s.update(accepted?"Inspeção em andamento":"Inspeção bloqueada",accepted?"Um toque no menu enviado; aguardando inventário e carga.":"Gesto recusado. Nenhuma repetição automática.");}
                else if(accepted){testSentAt=SystemClock.elapsedRealtime();testSent=true;s.update("Conferindo resultado","Toque enviado; aguardando confirmação visual em um novo quadro.");}else s.update("Renovando evidência","Gesto não foi enviado; aguardar um quadro novo.");
            }
        };
        Runnable completed=()->s.report.event("gesture_completed","Sistema concluiu o gesto; confirmar na imagem.");
        if(pending.inspection)control.tapInventory(pending.box.exactCenterX(),pending.box.exactCenterY(),bitmap.getWidth(),bitmap.getHeight(),captured,token,epoch,started,completed);
        else control.tap(pending.box.exactCenterX(),pending.box.exactCenterY(),bitmap.getWidth(),bitmap.getHeight(),captured,token,epoch,started,completed);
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
            boolean labelDiagnostic=s.diagnostic && !s.inspection;
            HudHealth.Reading hud=labelDiagnostic?null:HudReader.health(bitmap,text);
            InventoryEvidence.Reading inventory=labelDiagnostic?null:HudReader.inventory(bitmap,text);
            String zone=knowledge.zone(raw);
            Double health=null;
            if(labelDiagnostic)health=Evidence.labeledHealth(raw);else if(hud!=null)health=hud.percent();
            // Only panel-anchored percentages are cargo evidence; chat is ignored.
            Double load=labelDiagnostic?Evidence.labeledPercent(raw,"carga|peso|load|weight"):inventory==null?null:inventory.effective();
            if(s.inspection)inspect(bitmap,text,hud,inventory,zone,token,epoch);
            DecisionEngine.Plan plan=s.engine.decide(new DecisionEngine.State(health,load,null,false,false,false,false,false));
            try{s.report.evidence(new JSONObject().put("health",health==null?JSONObject.NULL:health).put("load",load==null?JSONObject.NULL:load)
                .put("health_source",labelDiagnostic?"diagnostic_label":hud==null?"unavailable":"albion_hud_red_blue")
                .put("hud",hud==null?JSONObject.NULL:new JSONObject().put("current",hud.current()).put("maximum",hud.maximum()).put("left",hud.left()).put("top",hud.top()).put("right",hud.right()).put("bottom",hud.bottom()).put("red_ratio",hud.red()).put("blue_ratio",hud.blue()))
                .put("load_source",labelDiagnostic?"diagnostic_label":inventory!=null && inventory.effective()!=null?"inventory_panel":"unavailable")
                .put("inventory_open",inventory!=null).put("inventory_scan_complete",false)
                .put("inventory",inventory==null?JSONObject.NULL:new JSONObject().put("load_current",inventory.current()==null?JSONObject.NULL:inventory.current()).put("load_secondary",inventory.secondary()==null?JSONObject.NULL:inventory.secondary()).put("load_effective",inventory.effective()==null?JSONObject.NULL:inventory.effective()).put("source",inventory.source()))
                .put("inspection_state",s.inspection?inspectionTask.state().name():"NOT_REQUESTED")
                .put("frame_index",s.frames).put("captured_ms",captured)
                .put("zone",zone==null?JSONObject.NULL:zone).put("catalogue_items",knowledge.itemCount).put("catalogue_zones",knowledge.zoneCount).put("goal",plan.goal().name()).put("reason",plan.reason()).put("ocr",raw.substring(0,Math.min(3000,raw.length()))).put("frame_epoch",epoch).put("ocr_ms",SystemClock.elapsedRealtime()-captured).put("capture_width",bitmap.getWidth()).put("capture_height",bitmap.getHeight()),bitmap);}catch(JSONException e){s.report.event("json_error",e.toString());}
            if(s.inspection){
                InspectionTask.State state=inspectionTask.state();
                String note=state==InspectionTask.State.COMPLETE?(inventory==null || inventory.effective()==null?"Inspeção concluída; inventário não legível no quadro atual.":"Carga atual "+inventory.current()+"%; indicador secundário "+(inventory.secondary()==null?"não lido":inventory.secondary()+"%")+". "+plan.reason()):state==InspectionTask.State.FAILED?"Tempo esgotado ou toque recusado. Exporte o relatório; nenhum novo toque será enviado.":state==InspectionTask.State.SENT?"Um toque enviado. Aguardando reconhecer o inventário e a carga.":"Aguardando vida, mapa e botão reconhecidos para abrir o inventário.";
                s.update(inspectionLabel(state),note+" Esta versão não movimenta o personagem nem realiza vendas.");
            }else if(s.diagnostic){
                if(Evidence.diagnosticConfirmation(raw) && testSent && captured>testSentAt && !testConfirmed){testConfirmed=true;s.confirmed++;s.report.event("test_result","Toque confirmado por OCR de um quadro posterior.");s.update("Teste confirmado","Captura → OCR → gesto → resultado observado. Isto não valida o Albion.");return;}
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
                s.update(goalLabel(plan.goal()),(health==null?"Vida não reconhecida. ":String.format(java.util.Locale.ROOT,"Vida %.0f%%. ",health))+plan.reason()+" Coleta, combate, rotas e vendas ainda indisponíveis nesta versão.");
            }
        }).addOnFailureListener(error->{if(s.active && token==s.token)s.update("Falha de OCR",error.getMessage()==null?error.toString():error.getMessage());})
          .addOnCompleteListener(task->finish(bitmap));
        return true;
    }
    private void inspect(Bitmap bitmap,Text text,HudHealth.Reading hud,InventoryEvidence.Reading inventory,String zone,long token,int epoch){
        Session s=Session.INSTANCE;InspectionTask.State state=inspectionTask.observe(inventory!=null && inventory.effective()!=null,SystemClock.elapsedRealtime());
        if(state==InspectionTask.State.COMPLETE){target=null;if(!inspectionConfirmed){inspectionConfirmed=true;s.confirmed++;s.report.event("inventory_confirmed","Carga atual="+inventory.current()+"; secundária="+inventory.secondary()+"; quadro="+s.frames+". Sem ações em itens ou no mundo.");}return;}
        if(state!=InspectionTask.State.WAITING || hud==null || hud.percent()<45 || inventory!=null || zone==null)return;
        Rect zoneBox=null;for(Text.TextBlock block:text.getTextBlocks())for(Text.Line line:block.getLines())if(Evidence.normal(line.getText()).equals(Evidence.normal(zone)))zoneBox=line.getBoundingBox();
        Rect button=InventoryButton.find(bitmap);
        if(zoneBox!=null && button!=null && inspectionTask.offer())target=new DiagnosticTarget(bitmap,button,token,epoch,true,java.util.Arrays.asList(new Rect(hud.left(),hud.top(),hud.right(),hud.bottom()),zoneBox));
    }
    private String inspectionLabel(InspectionTask.State state){return switch(state){case WAITING->"Aguardando tela do jogo";case PENDING->"Confirmando botão";case SENT->"Aguardando inventário";case COMPLETE->"Inventário inspecionado";case FAILED->"Inspeção não concluída";};}
    private String goalLabel(DecisionEngine.Goal goal){return switch(goal){case ASSESS->"Conferir personagem";case RECOVER->"Recuperar vida";case SELL->"Venda indicada";case GATHER->"Coleta indicada";case HUNT->"Caça indicada";case PREPARE->"Preparar equipamentos";};}
    private void finish(Bitmap bitmap){bitmap.recycle();busy.set(false);}
    private boolean black(Bitmap bitmap){int dark=0,total=0;for(int y=0;y<bitmap.getHeight();y+=Math.max(1,bitmap.getHeight()/40))for(int x=0;x<bitmap.getWidth();x+=Math.max(1,bitmap.getWidth()/40)){int p=bitmap.getPixel(x,y);if(((p>>16)&255)<10&&((p>>8)&255)<10&&(p&255)<10)dark++;total++;}return dark>total*.995;}
    @Override public void close(){recognizer.close();}
}
