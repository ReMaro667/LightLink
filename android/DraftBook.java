package local.lightlink;

import java.util.*;
import org.json.*;

/** UI-thread only. State survives Android recreation via a bounded Bundle, not a chat database. */
final class DraftBook {
    static final class Pending {
        final String id;
        final String submitted;
        Pending(String id,String submitted){this.id=id;this.submitted=submitted;}
    }
    private final Map<String,String> drafts=new LinkedHashMap<>();
    private final Map<String,Pending> pending=new LinkedHashMap<>();
    private final Map<String,List<JSONObject>> files=new LinkedHashMap<>();

    List<JSONObject> files(String key){return files.getOrDefault(key,Collections.emptyList());}
    void attach(String key,JSONObject item){
        files.computeIfAbsent(key,k->new ArrayList<>()).add(item);
    }
    void remove(String key,JSONObject item){
        if(files.containsKey(key)&&files.get(key).remove(item)&&files.get(key).isEmpty())files.remove(key);
    }

    String get(String key){return drafts.get(key);}
    Pending pending(String key){return pending.get(key);}
    void put(String key,String text){
        drafts.remove(key);
        if(!text.isEmpty())drafts.put(key,text);
    }
    void forget(String id){
        String prefix=id+"/";
        drafts.keySet().removeIf(key->key.startsWith(prefix));
        pending.keySet().removeIf(key->key.startsWith(prefix));
        files.keySet().removeIf(key->key.startsWith(prefix));
    }
    void clear(){drafts.clear();pending.clear();files.clear();}
    Pending begin(String key,String body){
        Pending p=new Pending(UUID.randomUUID().toString(),body.trim());
        pending.put(key,p);
        put(key,body);
        return p;
    }
    void rejected(String key){pending.remove(key);}
    String delivered(String key,String nextKey,String current){
        Pending p=pending.remove(key);
        files.remove(key);
        String keep=p!=null&&p.submitted.equals(current.trim())?"":current;
        drafts.remove(key);
        put(nextKey,keep);
        return keep;
    }

    String snapshot() throws JSONException {
        // Keep room for other Android state in the Binder transaction, including UTF-16 text.
        JSONArray rows=new JSONArray();
        LinkedHashSet<String> all=new LinkedHashSet<>(drafts.keySet());
        all.addAll(pending.keySet());
        all.addAll(files.keySet());
        ArrayList<String> keys=new ArrayList<>(all);
        Collections.reverse(keys);
        int size=0;
        for(String key:keys){
            JSONObject row=new JSONObject().put("key",key).put("body",drafts.getOrDefault(key,""));
            if(files.containsKey(key))row.put("files",new JSONArray(files.get(key)));
            Pending p=pending.get(key);
            if(p!=null)row.put("requestId",p.id).put("sent",p.submitted);
            int n=row.toString().length();
            if(size+n>96000)continue;
            rows.put(row);size+=n;
        }
        return rows.toString();
    }
    void restore(String snapshot)throws JSONException{
        JSONArray rows=new JSONArray(snapshot);
        clear();
        for(int i=rows.length()-1;i>=0;i--){
            JSONObject row=rows.getJSONObject(i);
            String key=row.getString("key");
            put(key,row.getString("body"));
            JSONArray saved=row.optJSONArray("files");
            if(saved!=null)for(int j=0;j<saved.length();j++)attach(key,saved.getJSONObject(j));
            if(row.has("requestId"))pending.put(key,new Pending(row.getString("requestId"),row.getString("sent")));
        }
    }
}
