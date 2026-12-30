package local.lightlink;

import java.util.*;
import org.json.*;

/** Presentation only. Link.Transcript must retain the original rows for prefix deltas. */
final class ChatRows {
    static final class Row {
        final String key;
        final boolean me, header;
        final List<String> parts=new ArrayList<>();
        final List<String> answer;
        int progress;
        boolean answerStarted;

        Row(String key,boolean me,List<String> answer){
            this.key=key;
            this.me=me;
            this.answer=answer;
            header=!me&&answer.isEmpty();
        }
        void add(String text,String phase){
            if(!me){
                answer.add(text);
                // A live or interrupted turn must always have readable text.
                // Old servers have no phases. Keep at least the last segment visible.
                if(!answerStarted)progress=parts.size();
                if("final_answer".equals(phase)||"partial_answer".equals(phase))answerStarted=true;
            }
            parts.add(text);
        }
        boolean same(Row other){
            return key.equals(other.key)&&header==other.header&&me==other.me
                    &&progress==other.progress&&parts.equals(other.parts)
                    &&(!header||answer.equals(other.answer));
        }
    }

    static List<Row> group(JSONArray lines)throws JSONException{
        List<Row> rows=new ArrayList<>();
        Map<String,List<String>> answers=new HashMap<>();
        Map<String,Integer> segments=new HashMap<>();
        String current="";
        Row row=null;
        int legacy=0;
        for(int i=0;i<lines.length();i++){
            JSONObject item=lines.getJSONObject(i);
            String text=item.getString("text");
            if(text.trim().isEmpty())continue;
            boolean me="me".equals(item.getString("role"));
            String id=item.optString("turnId","");
            if(id.isEmpty()&&me)legacy++;
            String turn=id.isEmpty()?"legacy:"+legacy:"turn:"+id;
            if(me||row==null||row.me||!turn.equals(current)){
                current=turn;
                int segment=segments.getOrDefault(turn,0);
                segments.put(turn,segment+1);
                row=new Row(turn+"/"+segment,me,answers.computeIfAbsent(turn,k->new ArrayList<>()));
                rows.add(row);
            }
            row.add(text,item.optString("phase",""));
        }
        return rows;
    }
}
