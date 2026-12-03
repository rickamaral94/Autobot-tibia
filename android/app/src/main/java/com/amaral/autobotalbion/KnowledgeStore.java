package com.amaral.autobotalbion;
import android.content.Context;
import org.json.*;
import java.io.*;
import java.util.*;
import java.util.zip.GZIPInputStream;
import com.amaral.autobotalbion.core.Evidence;
public final class KnowledgeStore {
    private final Map<String,String> zones=new HashMap<>();
    public final int itemCount,zoneCount;
    public KnowledgeStore(Context context) throws IOException,JSONException {
        try(InputStream in=new GZIPInputStream(context.getAssets().open("catalog.json.gz"));ByteArrayOutputStream out=new ByteArrayOutputStream()){
            byte[] buffer=new byte[8192];int read;while((read=in.read(buffer))!=-1)out.write(buffer,0,read);
            JSONObject root=new JSONObject(out.toString("UTF-8"));JSONArray areas=root.getJSONArray("zones");zoneCount=areas.length();itemCount=root.getJSONArray("items").length();
            for(int i=0;i<areas.length();i++){String name=areas.getJSONObject(i).getString("name");zones.put(Evidence.normal(name),name);}
        }
    }
    public String zone(String text){String found=null;for(String line:text.split("\\n")){String name=zones.get(Evidence.normal(line.replaceAll("\\b[0-9]{1,2}:[0-9]{2}\\b","")));if(name!=null){if(found!=null && !found.equals(name))return null;found=name;}}return found;}
}
