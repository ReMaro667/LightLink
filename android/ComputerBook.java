package local.lightlink;

import java.util.*;
import org.json.*;

/** Immutable snapshots. Commit the whole book in PairVault before activating a change. */
final class ComputerBook {
    static final class Entry {
        final String id, pin, name, alias, saved, project, thread;
        Entry(String id,String pin,String name,String alias,String saved){
            this(id,pin,name,alias,saved,"","");
        }
        Entry(String id,String pin,String name,String alias,String saved,String project,String thread){
            this.project=project;this.thread=thread;
            this.id=id;this.pin=pin;this.name=name;this.alias=alias;this.saved=saved;
        }
        String title(){
            return !alias.isEmpty()?alias:!name.isEmpty()?name:"电脑 "+shortId();
        }
        String shortId(){return pin.substring(0,6).toUpperCase(Locale.ROOT);}
        String draftKey(String project,String thread){return id+"/"+project+"/"+thread;}
    }

    final Map<String,Entry> entries;
    final String selected;
    private ComputerBook(Map<String,Entry> rows,String selected){
        if(rows.isEmpty()?!selected.isEmpty():!rows.containsKey(selected))throw new IllegalArgumentException();
        entries=Collections.unmodifiableMap(rows);
        this.selected=selected;
    }
    static ComputerBook empty(){return new ComputerBook(Collections.emptyMap(),"");}
    Entry active(){return entries.get(selected);}
    private Entry require(String id){
        Entry row=entries.get(id);
        if(row==null)throw new IllegalArgumentException();
        return row;
    }
    static ComputerBook load(String value,String previousId)throws Exception{
        if(value.isEmpty())return empty();
        if(value.startsWith("LC1|")){
            Link legacy=new Link(value);
            String id=previousId.isEmpty()?UUID.randomUUID().toString():previousId;
            return new ComputerBook(Collections.singletonMap(id,new Entry(id,legacy.pin,"","",value)),id);
        }
        JSONObject data=new JSONObject(value);
        if(data.getInt("format")!=1)throw new JSONException("未知配对格式");
        Map<String,Entry> rows=new LinkedHashMap<>();
        Set<String> pins=new HashSet<>();
        JSONArray list=data.getJSONArray("computers");
        for(int i=0;i<list.length();i++){
            JSONObject item=list.getJSONObject(i);
            String id=item.getString("id"),saved=item.getString("saved");
            String pin=new Link(saved).pin;
            if(id.isEmpty()||id.contains("/")||rows.containsKey(id)||!pins.add(pin))
                throw new JSONException("电脑记录无效");
            rows.put(id,new Entry(id,pin,item.optString("name"),item.optString("alias"),saved,
                    item.optString("project"),item.optString("thread")));
        }
        return new ComputerBook(rows,data.getString("selected"));
    }
    String snapshot()throws JSONException{
        JSONArray list=new JSONArray();
        for(Entry e:entries.values())list.put(new JSONObject().put("id",e.id)
                .put("alias",e.alias).put("name",e.name).put("saved",e.saved)
                .put("project",e.project).put("thread",e.thread));
        return new JSONObject().put("format",1).put("selected",selected).put("computers",list).toString();
    }
    ComputerBook add(Link link){
        // A new grant gets its own draft and receipt namespace, even on the same PC.
        String id=UUID.randomUUID().toString();
        Map<String,Entry> rows=new LinkedHashMap<>(entries);
        String name="",alias="";
        for(Entry old:entries.values())if(old.pin.equals(link.pin)){
            rows.remove(old.id);name=old.name;alias=old.alias;break;
        }
        rows.put(id,new Entry(id,link.pin,name,alias,link.snapshot()));
        return new ComputerBook(rows,id);
    }
    ComputerBook select(String id){
        require(id);
        return new ComputerBook(entries,id);
    }
    ComputerBook remove(String id){
        require(id);
        Map<String,Entry> rows=new LinkedHashMap<>(entries);
        rows.remove(id);
        if(rows.isEmpty())return empty();
        return new ComputerBook(rows,id.equals(selected)?rows.keySet().iterator().next():selected);
    }
    private ComputerBook replace(Entry entry){
        Map<String,Entry> rows=new LinkedHashMap<>(entries);
        rows.put(entry.id,entry);
        return new ComputerBook(rows,selected);
    }
    ComputerBook rename(String id,String alias){
        Entry e=require(id);
        return replace(new Entry(id,e.pin,e.name,alias.trim(),e.saved,e.project,e.thread));
    }
    // Store only IDs, never message bodies or conversation titles, in the encrypted book.
    ComputerBook remember(String project,String thread){
        Entry e=active();
        if(e==null||thread.isEmpty()||(e.project.equals(project)&&e.thread.equals(thread)))return this;
        return replace(new Entry(e.id,e.pin,e.name,e.alias,e.saved,project,thread));
    }
    ComputerBook sync(Link link,String name){
        Entry e=active();
        if(e==null||!e.pin.equals(link.pin))return this;
        String saved=link.snapshot();
        if(e.name.equals(name)&&e.saved.equals(saved))return this;
        return replace(new Entry(e.id,e.pin,name,e.alias,saved,e.project,e.thread));
    }
}
