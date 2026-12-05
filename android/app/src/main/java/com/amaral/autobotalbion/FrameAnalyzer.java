package com.amaral.autobotalbion;

import android.graphics.Bitmap;
import android.graphics.Rect;
import android.os.SystemClock;
import com.google.mlkit.vision.common.InputImage;
import com.google.mlkit.vision.text.*;
import com.google.mlkit.vision.text.latin.TextRecognizerOptions;
import com.amaral.autobotalbion.core.*;
import org.json.*;
import java.util.List;
import java.util.concurrent.atomic.AtomicBoolean;

public final class FrameAnalyzer implements AutoCloseable {
    private final KnowledgeStore knowledge;
    private final TextRecognizer recognizer;
    private final InventoryCalibration calibration;
    private final RouteEvidence routeEvidence = new RouteEvidence();
    public FrameAnalyzer(android.content.Context context) throws java.io.IOException,JSONException {
        knowledge = new KnowledgeStore(context);
        recognizer = TextRecognition.getClient(TextRecognizerOptions.DEFAULT_OPTIONS);
        calibration = InventoryCalibrationStore.load(context);
    }
    private final AtomicBoolean busy=new AtomicBoolean();
    private final InspectionTask inspectionTask=new InspectionTask(SystemClock.elapsedRealtime());
    private boolean inspectionConfirmed;
    private boolean panelReported;
    private boolean failureReported;
    private String inspectionWait = "Aguardando o primeiro quadro.";
    private String lastWaitReason = "";
    private volatile boolean testSent=false,testPending=false,testConfirmed=false;
    private volatile long testSentAt=Long.MAX_VALUE;
    private volatile DiagnosticTarget target;
    private static final class Patch {
        final Rect box;final int[] pixels;
        Patch(Bitmap bitmap,Rect bounds){box=new Rect(bounds);box.inset(-4,-4);box.intersect(0,0,bitmap.getWidth(),bitmap.getHeight());pixels=new int[box.width()*box.height()];bitmap.getPixels(pixels,0,box.width(),box.left,box.top,box.width(),box.height());}
        boolean matches(Bitmap bitmap){int[] actual=new int[pixels.length];bitmap.getPixels(actual,0,box.width(),box.left,box.top,box.width(),box.height());return PixelMatch.same(pixels,actual);}
    }
    private static final class DiagnosticTarget {
        final Patch primary;
        final InventoryCalibration.Point inventory;
        final int width, height, epoch;
        final long token, created;

        DiagnosticTarget(Bitmap bitmap, Rect bounds, long token, int epoch) {
            this(bitmap, new Patch(bitmap, bounds), null, token, epoch);
        }

        DiagnosticTarget(Bitmap bitmap, InventoryCalibration.Point inventory, long token, int epoch) {
            this(bitmap, null, inventory, token, epoch);
        }

        private DiagnosticTarget(Bitmap bitmap, Patch primary, InventoryCalibration.Point inventory,
                                 long token, int epoch) {
            this.primary = primary;
            this.inventory = inventory;
            width = bitmap.getWidth();
            height = bitmap.getHeight();
            this.token = token;
            this.epoch = epoch;
            created = SystemClock.elapsedRealtime();
        }

        boolean sameGeometry(Bitmap bitmap) {
            return bitmap.getWidth() == width && bitmap.getHeight() == height;
        }
    }
    // OCR locates the diagnostic target. A later captured frame must still contain
    // its pixels before the existing 1500 ms gesture guard can authorize a touch.
    private boolean revalidateTarget(Bitmap bitmap,long captured,long token,int epoch){
        DiagnosticTarget pending=target;Session s=Session.INSTANCE;
        if(pending==null)return false;
        target=null;
        boolean inspect = pending.inventory != null;
        if (inspect && inspectionTask.observe(false, false, captured) != InspectionTask.State.PENDING) return false;
        if (!s.active || (inspect ? !s.inspection : !s.diagnostic) || pending.token != token
                || pending.epoch != epoch || token != s.token || epoch != s.epoch
                || SystemClock.elapsedRealtime() - pending.created > 5000) {
            if (inspect && s.active && token == s.token) inspectionTask.changed();
            return false;
        }
        InventoryCalibration.Point currentButton = inspect && pending.sameGeometry(bitmap)
                ? matchInventoryButton(bitmap) : null;
        boolean matches = pending.sameGeometry(bitmap) && (inspect
                ? pending.inventory.equals(currentButton) : pending.primary.matches(bitmap));
        if (!matches) {
            if (inspect) inspectionTask.changed();
            s.report.event("target_changed", "Controle mudou de posição ou deixou de ser reconhecido.");
            return false;
        }
        AlbionAccessibilityService control = AlbionAccessibilityService.connected;
        if (control == null || testSent || testPending) {
            if (inspect) inspectionTask.changed();
            return false;
        }
        testPending = true;
        s.report.event("target_revalidated", inspect
                ? "Controle de inventário localizado em dois quadros."
                : "Alvo do diagnóstico confirmado em um quadro posterior.");
        java.util.function.Consumer<Boolean> started = accepted -> {
            testPending = false;
            if (!s.active || token != s.token) return;
            long now = SystemClock.elapsedRealtime();
            if (inspect) {
                inspectionTask.dispatched(accepted, now);
                s.update(accepted ? "Toque enviado" : "Inspeção bloqueada",
                        accepted ? "Aguardando aparecer o painel do inventário." : "O Android recusou o gesto.");
            } else if (accepted) {
                testSentAt = now;
                testSent = true;
                s.update("Conferindo resultado", "Toque enviado; aguardando confirmação visual em um novo quadro.");
            } else {
                s.update("Renovando evidência", "Gesto não enviado; aguardando outro quadro.");
            }
        };
        Runnable completed = () -> s.report.event("gesture_completed", "Android concluiu o gesto; falta confirmar o efeito na tela.");
        if (inspect) {
            control.tapInventory(currentButton.x(), currentButton.y(), pending.width, pending.height,
                    captured, token, epoch, started, completed);
        } else {
            control.tap(pending.primary.box.exactCenterX(), pending.primary.box.exactCenterY(),
                    pending.width, pending.height, captured, token, epoch, started, completed);
        }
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
            String zone = inventory == null && !labelDiagnostic
                    ? knowledge.zone(HudReader.lines(text), bitmap.getWidth(), bitmap.getHeight()) : null;
            Double health=null;
            if(labelDiagnostic)health=Evidence.labeledHealth(raw);else if(hud!=null)health=hud.percent();
            // Only panel-anchored percentages are cargo evidence; chat is ignored.
            Double load=labelDiagnostic?Evidence.labeledPercent(raw,"carga|peso|load|weight"):inventory==null?null:inventory.effective();
            if (s.inspection) {
                if (inspectionTask.sentAt() >= 0 && captured > inspectionTask.sentAt()) {
                    s.report.firstGestureResult(bitmap, s.frames, captured - inspectionTask.sentAt());
                }
                inspect(bitmap, hud, inventory, captured, token, epoch);
            }
            RouteEvidence.Reading basis = routeEvidence.observe(epoch, captured, zone, inventory != null, load);
            DecisionEngine.Plan plan = s.engine.decide(
                    new DecisionEngine.State(health, basis.load(), null, false, false, false, false, false));
            boolean advisingReturn = !labelDiagnostic && plan.goal() == DecisionEngine.Goal.SELL
                    && basis.load() != null && basis.load() >= DecisionEngine.RETURN_LOAD_PERCENT;
            List<KnowledgeStore.Zone> route = advisingReturn ? knowledge.returnRoute(basis.zone()) : List.of();
            String routeBlocker = advisingReturn && route.isEmpty()
                    ? (basis.zone() == null ? "ZONE_NOT_OBSERVED" : "NO_STATIC_ROYAL_ROUTE") : null;
            String routeNote = routeBlocker == null ? "" : basis.zone() == null
                    ? " Deixe o nome da região visível para montar o trajeto."
                    : " O atlas não tem trajeto azul/amarelo para esta região.";
            s.returnHint = route.isEmpty() ? null : returnHint(route, basis);
            try{s.report.evidence(new JSONObject().put("health",health==null?JSONObject.NULL:health).put("load",load==null?JSONObject.NULL:load)
                .put("health_source",labelDiagnostic?"diagnostic_label":hud==null?"unavailable":"albion_hud_red_blue")
                .put("hud",hud==null?JSONObject.NULL:new JSONObject().put("current",hud.current()).put("maximum",hud.maximum()).put("left",hud.left()).put("top",hud.top()).put("right",hud.right()).put("bottom",hud.bottom()).put("red_ratio",hud.red()).put("blue_ratio",hud.blue()))
                .put("load_source",labelDiagnostic?"diagnostic_label":inventory!=null && inventory.effective()!=null?"inventory_panel":"unavailable")
                .put("inventory_open",inventory!=null).put("inventory_scan_complete",false)
                .put("inventory",inventory==null?JSONObject.NULL:new JSONObject().put("load_current",inventory.current()==null?JSONObject.NULL:inventory.current()).put("load_secondary",inventory.secondary()==null?JSONObject.NULL:inventory.secondary()).put("load_effective",inventory.effective()==null?JSONObject.NULL:inventory.effective()).put("source",inventory.source()))
                .put("inspection_state",s.inspection?inspectionTask.state().name():"NOT_REQUESTED")
                .put("inspection_failure",s.inspection?inspectionTask.failure().name():JSONObject.NULL)
                .put("inventory_gesture_at_ms",inspectionTask.sentAt()<0?JSONObject.NULL:inspectionTask.sentAt())
                .put("inventory_panel_at_ms",inspectionTask.panelAt()<0?JSONObject.NULL:inspectionTask.panelAt())
                .put("frame_index",s.frames).put("captured_ms",captured)
                .put("zone",nullable(zone))
                .put("planning_zone", nullable(basis.zone()))
                .put("planning_zone_age_ms", nullable(basis.zoneAgeMs()))
                .put("planning_load", nullable(basis.load()))
                .put("planning_load_age_ms", nullable(basis.loadAgeMs()))
                .put("return_route", route.isEmpty() ? JSONObject.NULL : routeJson(route))
                .put("return_route_blocker", nullable(routeBlocker))
                .put("catalogue_items",knowledge.itemCount).put("catalogue_zones",knowledge.zoneCount).put("goal",plan.goal().name()).put("reason",plan.reason()).put("ocr",raw.substring(0,Math.min(3000,raw.length()))).put("frame_epoch",epoch).put("ocr_ms",SystemClock.elapsedRealtime()-captured).put("capture_width",bitmap.getWidth()).put("capture_height",bitmap.getHeight()),bitmap);}catch(JSONException e){s.report.event("json_error",e.toString());}
            if(s.inspection){
                InspectionTask.State state=inspectionTask.state();
                String note = switch (state) {
                    case WAITING -> inspectionWait;
                    case PENDING -> "Controle localizado. Aguardando um quadro novo para confirmar a posição.";
                    case SENT -> "Toque enviado. Aguardando aparecer o painel.";
                    case PANEL_OPEN -> "Painel detectado. Aguardando leitura dos percentuais de carga.";
                    case COMPLETE -> inventory == null || inventory.effective() == null
                            ? "Inspeção concluída. Carga indisponível no quadro atual."
                            : "Carga atual " + inventory.current() + "%; indicador secundário "
                                + (inventory.secondary() == null ? "não lido" : inventory.secondary() + "%")
                                + ". " + plan.reason();
                    case FAILED -> inspectionFailure();
                };
                s.update(inspectionLabel(state), note + (state == InspectionTask.State.COMPLETE ? routeNote : ""));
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
                s.update(goalLabel(plan.goal()),(health==null?"Vida não reconhecida. ":String.format(java.util.Locale.ROOT,"Vida %.0f%%. ",health))+plan.reason()+routeNote);
            }
        }).addOnFailureListener(error->{if(s.active && token==s.token)s.update("Falha de OCR",error.getMessage()==null?error.toString():error.getMessage());})
          .addOnCompleteListener(task->finish(bitmap));
        return true;
    }
    private static Object nullable(Object value) {
        return value == null ? JSONObject.NULL : value;
    }

    private JSONObject routeJson(List<KnowledgeStore.Zone> route) throws JSONException {
        JSONArray steps = new JSONArray();
        for (KnowledgeStore.Zone zone : route) {
            steps.put(new JSONObject().put("id", zone.id()).put("name", zone.name()).put("color", zone.color()));
        }
        return new JSONObject()
                .put("source", "bundled_atlas")
                .put("atlas_revision", knowledge.atlasRevision)
                .put("destination", route.get(route.size() - 1).name())
                .put("next_zone", route.size() > 1 ? route.get(1).name() : JSONObject.NULL)
                .put("steps", steps);
    }

    private static Session.ReturnHint returnHint(List<KnowledgeStore.Zone> route, RouteEvidence.Reading basis) {
        String city = route.get(route.size() - 1).name();
        String next = route.size() == 1 ? "Na cidade: " + city : "Próxima saída: " + route.get(1).name();
        List<String> names = route.stream().map(KnowledgeStore.Zone::name).collect(java.util.stream.Collectors.toList());
        String summary = "Retorno pelo atlas: " + String.join(" → ", names) + ". " + next + ".";
        if (basis.zoneAgeMs() > 0) summary += " Origem lida antes de abrir a mochila.";
        if (basis.loadAgeMs() > 0) summary += " Baseado na última leitura de carga.";
        return new Session.ReturnHint(next, summary);
    }

    private void inspect(Bitmap bitmap, HudHealth.Reading hud, InventoryEvidence.Reading inventory,
                         long captured, long token, int epoch) {
        Session s = Session.INSTANCE;
        boolean hasLoad = inventory != null && inventory.effective() != null;
        InspectionTask.State state = inspectionTask.observe(inventory != null, hasLoad, captured);
        if (inspectionTask.panelAt() >= 0 && !panelReported) {
            panelReported = true;
            long sentAt = inspectionTask.sentAt();
            s.report.event("inventory_panel_observed", sentAt < 0
                    ? "Painel já aberto, sem toque."
                    : "Painel visto " + (inspectionTask.panelAt() - sentAt) + " ms após o toque.");
        }
        if (state == InspectionTask.State.COMPLETE) {
            target = null;
            if (!inspectionConfirmed && hasLoad) {
                inspectionConfirmed = true;
                s.confirmed++;
                s.report.event("inventory_confirmed", "Carga atual=" + inventory.current()
                        + "; secundária=" + inventory.secondary() + "; quadro=" + s.frames
                        + "; leitura após painel=" + (captured - inspectionTask.panelAt()) + " ms.");
            }
            return;
        }
        if (state == InspectionTask.State.FAILED && !failureReported) {
            failureReported = true;
            s.report.event("inventory_inspection_failed", inspectionTask.failure() + ": " + inspectionFailure());
        }
        if (state != InspectionTask.State.WAITING || testPending) return;
        if (hud != null && hud.percent() < 45) {
            setInspectionWait("Vida baixa reconhecida. Aguardando para abrir o inventário.", s);
            return;
        }
        if (calibration == null) {
            setInspectionWait("Marque o botão do inventário no Autobot ou abra a mochila para leitura.", s);
            return;
        }
        InventoryCalibration.Point button = matchInventoryButton(bitmap);
        if (button == null) {
            setInspectionWait("O botão marcado não corresponde à tela atual. Confira o HUD e a calibração.", s);
            return;
        }
        if (inspectionTask.offer()) {
            target = new DiagnosticTarget(bitmap, button, token, epoch);
            s.report.event("inventory_target", "Marcado=" + button.x() + "," + button.y()
                    + "; quadro=" + s.frames + "; resolução=" + bitmap.getWidth() + "x" + bitmap.getHeight());
        }
    }

    private InventoryCalibration.Point matchInventoryButton(Bitmap bitmap) {
        return calibration == null ? null
                : calibration.match(bitmap.getWidth(), bitmap.getHeight(), bitmap::getPixel);
    }

    private void setInspectionWait(String reason, Session session) {
        inspectionWait = reason;
        if (!reason.equals(lastWaitReason)) {
            lastWaitReason = reason;
            session.report.event("inventory_wait", reason);
        }
    }

    private String inspectionFailure() {
        return switch (inspectionTask.failure()) {
            case GESTURE_REJECTED -> "O gesto foi recusado antes de confirmar a abertura.";
            case PANEL_TIMEOUT -> "Toque enviado. O painel não foi reconhecido em até 8 segundos.";
            case LOAD_TIMEOUT -> "Painel detectado. A carga não foi reconhecida em até 15 segundos.";
            case TARGET_TIMEOUT -> "O controle não foi confirmado dentro do tempo de inspeção. " + inspectionWait;
            case NONE -> "A inspeção terminou sem confirmação.";
        };
    }

    private String inspectionLabel(InspectionTask.State state) {
        return switch (state) {
            case WAITING -> "Procurando inventário";
            case PENDING -> "Confirmando controle";
            case SENT -> "Aguardando inventário";
            case PANEL_OPEN -> "Lendo carga";
            case COMPLETE -> "Inventário inspecionado";
            case FAILED -> "Inspeção não concluída";
        };
    }
    private String goalLabel(DecisionEngine.Goal goal){return switch(goal){case ASSESS->"Conferir personagem";case RECOVER->"Recuperar vida";case SELL->"Venda indicada";case GATHER->"Coleta indicada";case HUNT->"Caça indicada";case PREPARE->"Preparar equipamentos";};}
    private void finish(Bitmap bitmap){bitmap.recycle();busy.set(false);}
    private boolean black(Bitmap bitmap){int dark=0,total=0;for(int y=0;y<bitmap.getHeight();y+=Math.max(1,bitmap.getHeight()/40))for(int x=0;x<bitmap.getWidth();x+=Math.max(1,bitmap.getWidth()/40)){int p=bitmap.getPixel(x,y);if(((p>>16)&255)<10&&((p>>8)&255)<10&&(p&255)<10)dark++;total++;}return dark>total*.995;}
    @Override public void close(){recognizer.close();}
}
