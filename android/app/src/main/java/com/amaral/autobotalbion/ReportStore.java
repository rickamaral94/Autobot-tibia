package com.amaral.autobotalbion;

import android.content.Context;
import android.graphics.Bitmap;
import android.os.Build;
import org.json.*;
import java.io.*;
import java.util.zip.*;

public final class ReportStore {
    private final File dir;
    private JSONArray events=new JSONArray();
    private JSONObject observation=new JSONObject();
    public ReportStore(Context context){dir=new File(context.getFilesDir(),"session");dir.mkdirs();for(File f:files())f.delete();}
    private File[] files(){File[] f=dir.listFiles();return f==null?new File[0]:f;}
    public synchronized void event(String kind,String note){
        try{JSONObject e=new JSONObject().put("at_ms",System.currentTimeMillis()).put("kind",kind).put("note",note);events.put(e);
            if(events.length()>200){JSONArray kept=new JSONArray();for(int i=events.length()-200;i<events.length();i++)kept.put(events.get(i));events=kept;}
        }catch(JSONException ignored){/* bounded diagnostic fields only */}
    }
    public synchronized void evidence(JSONObject o,Bitmap bitmap){
        File temp=new File(dir,"latest.tmp"),target=new File(dir,"latest.jpg");
        try(FileOutputStream stream=new FileOutputStream(temp)){if(!bitmap.compress(Bitmap.CompressFormat.JPEG,85,stream))throw new IOException("Falha ao salvar captura");}
        catch(IOException e){temp.delete();event("frame_error",e.toString());return;}
        if(!temp.renameTo(target)){temp.delete();event("frame_error","Não foi possível substituir latest.jpg");return;}
        observation=o;
    }
    public synchronized File export(Context context) throws IOException {
        File out=new File(context.getCacheDir(),"Albion-Android-relatorio.zip");Session s=Session.INSTANCE;
        try(ZipOutputStream zip=new ZipOutputStream(new FileOutputStream(out))){
            JSONObject data=new JSONObject().put("format","autobot.albion.android.v1").put("version",BuildConfig.VERSION_NAME)
                .put("device",Build.MANUFACTURER+" "+Build.MODEL).put("api",Build.VERSION.SDK_INT)
                .put("status",s.status).put("detail",s.detail).put("frames",s.frames).put("gestures_sent",s.gestures).put("results_confirmed",s.confirmed)
                .put("evidence_paired",true).put("inspection_requested",s.inspection).put("diagnostic",s.diagnostic).put("game_executor_validated",false).put("observation",observation).put("events",events);
            zip.putNextEntry(new ZipEntry("report.json"));zip.write(data.toString(2).getBytes(java.nio.charset.StandardCharsets.UTF_8));zip.closeEntry();
            File image=new File(dir,"latest.jpg");if(image.isFile()){zip.putNextEntry(new ZipEntry("latest.jpg"));try(InputStream in=new FileInputStream(image)){byte[] buffer=new byte[8192];int count;while((count=in.read(buffer))!=-1)zip.write(buffer,0,count);}zip.closeEntry();}
        }catch(JSONException e){throw new IOException(e);}
        return out;
    }
}
