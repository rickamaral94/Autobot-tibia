package com.amaral.autobotalbion;

import android.app.*;
import android.content.*;
import android.graphics.Color;
import android.media.projection.MediaProjectionManager;
import android.net.Uri;
import android.os.*;
import android.provider.Settings;
import android.view.*;
import android.widget.*;

public final class MainActivity extends Activity {
    private TextView status,detail,counters,returnRoute;
    private boolean requestedDiagnostic,requestedInspection;
    private final Runnable refresh=this::render;
    @Override public void onCreate(Bundle state){
        super.onCreate(state);
        ScrollView scroll=new ScrollView(this);LinearLayout box=new LinearLayout(this);box.setOrientation(LinearLayout.VERTICAL);int pad=dp(22);box.setPadding(pad,pad,pad,pad);scroll.addView(box);
        TextView title=text("Autobot Albion · Android",24,Color.WHITE);box.addView(title);
        box.addView(text(BuildConfig.VERSION_NAME+" · Captura, OCR e planejamento local",15,0xff9ad8b5));
        box.addView(text("Base experimental. O controle automático de coleta, caça e venda no cliente Android ainda não está habilitado. Marque o botão do inventário uma vez no seu HUD para o app poder abrir a mochila e ler a carga. Não movimenta o personagem nem vende itens.",16,0xffd4dfda));
        status=text("Pronto",21,Color.WHITE);detail=text("",16,0xffd4dfda);counters=text("",14,0xff9ad8b5);box.addView(status);box.addView(detail);box.addView(counters);
        returnRoute = text("", 15, 0xff9ad8b5);
        returnRoute.setVisibility(View.GONE);
        box.addView(returnRoute);
        add(box,"1. Habilitar acessibilidade",()->startActivity(new Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)));
        add(box,"Permitir notificações (opcional)",()->{if(Build.VERSION.SDK_INT>=33)requestPermissions(new String[]{android.Manifest.permission.POST_NOTIFICATIONS},4);});
        add(box,"Testar captura e toque",()->request(true));
        add(box,"Observar Albion e planejar",()->request(false));
        add(box,"Calibrar botão do inventário",()->startActivity(new Intent(this,InventoryCalibrationActivity.class)));
        add(box,"Inspecionar inventário automaticamente",()->request(false,true));
        if(BuildConfig.DEBUG)add(box,"Testar inspeção automática",()->request(true,true));
        add(box,"Abrir Albion",this::openGame);
        add(box,"PARAR",()->{Session.INSTANCE.stop("Parada solicitada no painel.");startService(new Intent(this,CaptureService.class).setAction(CaptureService.STOP));});
        add(box,"Exportar relatório",this::shareReport);
        box.addView(text("Autorize a captura em cada sessão. Para o teste inicial, compartilhe a tela inteira. O processamento é local; o app não envia capturas nem solicita login. Tela bloqueada, captura encerrada ou aplicativo fora do escopo impedem novas ações.",14,0xffaabdb4));
        setContentView(scroll);
    }
    private int dp(int v){return Math.round(v*getResources().getDisplayMetrics().density);}
    private TextView text(String value,int size,int color){TextView t=new TextView(this);t.setText(value);t.setTextSize(size);t.setTextColor(color);t.setPadding(0,dp(10),0,dp(10));return t;}
    private void add(LinearLayout box,String title,Runnable action){Button b=new Button(this);b.setText(title);b.setAllCaps(false);b.setOnClickListener(v->action.run());box.addView(b,new LinearLayout.LayoutParams(-1,-2));}
    private void request(boolean diagnostic){request(diagnostic,false);}
    private void request(boolean diagnostic,boolean inspection){
        if(AlbionAccessibilityService.connected==null){Toast.makeText(this,"Habilite o serviço de acessibilidade do Autobot nas configurações.",Toast.LENGTH_LONG).show();startActivity(new Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS));return;}
        if(Session.INSTANCE.active){Toast.makeText(this,"Pare a sessão atual antes de iniciar outra captura.",Toast.LENGTH_LONG).show();return;}
        if (inspection && !diagnostic && InventoryCalibrationStore.load(this) == null) {
            Toast.makeText(this, "Use Observar Albion com a mochila fechada e depois Calibrar botão do inventário.",
                    Toast.LENGTH_LONG).show();
            return;
        }
        requestedDiagnostic=diagnostic;requestedInspection=inspection;startActivityForResult(getSystemService(MediaProjectionManager.class).createScreenCaptureIntent(),8);
    }
    @Override protected void onActivityResult(int request,int result,Intent data){
        super.onActivityResult(request,result,data);if(request!=8)return;
        if(result!=RESULT_OK || data==null){Session.INSTANCE.update("Captura não autorizada","Nenhum serviço nem gesto iniciado.");return;}
        Session.INSTANCE.begin(this,requestedDiagnostic,requestedInspection);
        try{startForegroundService(new Intent(this,CaptureService.class).setAction(CaptureService.START).putExtra("result",result).putExtra("data",data));
            if(requestedDiagnostic)startActivity(new Intent(this,DiagnosticActivity.class));else openGame();
        }catch(RuntimeException e){Session.INSTANCE.stop("Não foi possível iniciar a sessão: "+e.getMessage());}
    }
    private void openGame(){Intent intent=getPackageManager().getLaunchIntentForPackage(com.amaral.autobotalbion.core.TouchGate.ALBION_PACKAGE);if(intent==null){Toast.makeText(this,"Albion não encontrado neste aparelho.",Toast.LENGTH_LONG).show();return;}startActivity(intent);}
    private void render() {
        Session s = Session.INSTANCE;
        status.setText(s.status);
        detail.setText(s.detail);
        counters.setText("Quadros lidos: " + s.frames + " · Gestos enviados: " + s.gestures
                + " · Resultados confirmados: " + s.confirmed);
        Session.ReturnHint hint = s.returnHint;
        returnRoute.setVisibility(hint == null ? View.GONE : View.VISIBLE);
        returnRoute.setText(hint == null ? "" : (s.active ? "" : "Última leitura. ") + hint.summary());
    }
    private void shareReport(){
        try{if(Session.INSTANCE.report==null){Toast.makeText(this,"Inicie um teste primeiro.",Toast.LENGTH_SHORT).show();return;}
            Session.INSTANCE.report.export(this);Uri uri=Uri.parse("content://"+getPackageName()+".reports/report.zip");Intent send=new Intent(Intent.ACTION_SEND).setType("application/zip").putExtra(Intent.EXTRA_STREAM,uri).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);send.setClipData(ClipData.newRawUri("relatório",uri));startActivity(Intent.createChooser(send,"Exportar relatório do Autobot"));
        }catch(Exception e){Toast.makeText(this,"Falha ao exportar: "+e.getMessage(),Toast.LENGTH_LONG).show();}
    }
    @Override protected void onResume(){super.onResume();Session.INSTANCE.activity=getClass().getName();Session.INSTANCE.add(refresh);render();}
    @Override protected void onPause(){Session.INSTANCE.remove(refresh);super.onPause();}
}
