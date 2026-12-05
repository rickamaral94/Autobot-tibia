package com.amaral.autobotalbion;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.os.Build;
import org.json.*;
import java.io.*;
import java.util.zip.*;

public final class ReportStore {
    private final File dir;
    private JSONArray events=new JSONArray();
    private JSONObject observation=new JSONObject();
    private boolean gestureResultSaved;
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
    public synchronized Bitmap closedInventoryPreview() {
        if (!observation.has("inventory_open") || observation.optBoolean("inventory_open", true)
                || observation.isNull("hud")) return null;
        return BitmapFactory.decodeFile(new File(dir, "latest.jpg").getPath());
    }

    public synchronized void firstGestureResult(Bitmap bitmap, int frame, long elapsedMs) {
        if (gestureResultSaved) return;
        gestureResultSaved = true;
        File file = new File(dir, "first-after-gesture.jpg");
        try (FileOutputStream stream = new FileOutputStream(file)) {
            if (!bitmap.compress(Bitmap.CompressFormat.JPEG, 85, stream)) {
                throw new IOException("Falha ao salvar quadro após gesto.");
            }
        } catch (IOException failure) {
            file.delete();
            event("frame_error", failure.toString());
            return;
        }
        event("first_gesture_frame", "Quadro=" + frame + "; após toque=" + elapsedMs + " ms.");
    }

    private void appendImage(ZipOutputStream zip, String name) throws IOException {
        File image = new File(dir, name);
        if (!image.isFile()) return;
        zip.putNextEntry(new ZipEntry(name));
        try (InputStream in = new FileInputStream(image)) {
            byte[] buffer = new byte[8192];
            int length;
            while ((length = in.read(buffer)) != -1) zip.write(buffer, 0, length);
        }
        zip.closeEntry();
    }

    public synchronized File export(Context context) throws IOException {
        File out=new File(context.getCacheDir(),"Albion-Android-relatorio.zip");Session s=Session.INSTANCE;
        try(ZipOutputStream zip=new ZipOutputStream(new FileOutputStream(out))){
            JSONObject data=new JSONObject().put("format","autobot.albion.android.v1").put("version",BuildConfig.VERSION_NAME)
                .put("device",Build.MANUFACTURER+" "+Build.MODEL).put("api",Build.VERSION.SDK_INT)
                .put("status",s.status).put("detail",s.detail).put("frames",s.frames).put("gestures_sent",s.gestures).put("results_confirmed",s.confirmed)
                .put("evidence_paired",true).put("inspection_requested",s.inspection).put("diagnostic",s.diagnostic).put("game_executor_validated",false).put("observation",observation).put("events",events);
            zip.putNextEntry(new ZipEntry("report.json"));zip.write(data.toString(2).getBytes(java.nio.charset.StandardCharsets.UTF_8));zip.closeEntry();
            appendImage(zip, "latest.jpg");
            appendImage(zip, "first-after-gesture.jpg");
        }catch(JSONException e){throw new IOException(e);}
        return out;
    }
}
