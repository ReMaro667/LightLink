package local.lightlink;

import java.util.*;
import org.json.*;

/** One authenticated computer's inbox. Filtering never changes the open chat. */
final class ThreadIndex {
    final ArrayList<JSONObject> rows=new ArrayList<>();
    final Map<String,Integer> counts=new HashMap<>();
    String version="", problem="";
    boolean loaded;
    void clear(){
        rows.clear();counts.clear();loaded=false;version=problem="";
    }
    void update(JSONObject reply,Set<String> shared)throws JSONException{
        JSONArray threads=reply.getJSONArray("threads");
        clear();
        for(int i=0;i<threads.length();i++){
            JSONObject row=threads.optJSONObject(i);
            if(row==null||row.optString("id").isEmpty())continue;
            String key=row.optString("projectId");
            if(!shared.contains(key))continue;
            rows.add(row);
            counts.put(key,counts.getOrDefault(key,0)+1);
        }
        loaded=true;
        version=reply.optString("version","");
        if(reply.optInt("failed")>0)problem="部分项目暂未同步，正在重试";
    }
    JSONObject resume(ComputerBook.Entry pc){
        for(JSONObject row:rows){
            if(pc.project.equals(row.optString("projectId"))&&pc.thread.equals(row.optString("id")))return row;
        }
        return rows.isEmpty()?null:rows.get(0);
    }
    List<JSONObject> visible(Map<String,JSONObject> shared,String filter,String query){
        String term=query.trim().toLowerCase(Locale.ROOT);
        ArrayList<JSONObject> result=new ArrayList<>();
        for(JSONObject row:rows){
            String key=row.optString("projectId");
            JSONObject project=shared.get(key);
            if(project==null||(!filter.isEmpty()&&!key.equals(filter)))continue;
            if(term.isEmpty()||(project.optString("name")+" "+row.optString("title")+" "+row.optString("preview"))
                    .toLowerCase(Locale.ROOT).contains(term))result.add(row);
        }
        return result;
    }
}
