package local.lightlink;

import android.graphics.drawable.GradientDrawable;
import android.text.*;
import android.view.*;
import android.widget.*;
import org.json.*;
import java.util.*;

/** Inline composer for one request. Repeated polls must not wipe the user's choices. */
final class QuestionCard extends LinearLayout {
    final Main app;
    final JSONObject request;
    final JSONArray questions;
    final Object[] answers;
    final List<Set<Integer>> selected=new ArrayList<>();
    final String[] notes;
    final List<LinearLayout> rows=new ArrayList<>();
    int page;
    boolean collapsed;
    TextView submit;
    Glyph stop;
    EditText custom;
    QuestionCard(Main a,JSONObject request){
        super(a);app=a;this.request=request;questions=request.optJSONArray("questions");
        answers=new Object[questions.length()];
        notes=new String[answers.length];
        for(int i=0;i<answers.length;i++)selected.add(new LinkedHashSet<>());
        setOrientation(VERTICAL);
        setPadding(d(9),d(2),d(9),d(6));
        app.box(this,app.BG,22);
        ((GradientDrawable)getBackground()).setStroke(Math.max(1,d(1)),app.LINE);
        render();
    }
    int d(int n){return app.dp(n);}
    TextView action(String text,boolean primary,OnClickListener listener){
        TextView t=app.button(text,primary,listener);
        t.setTextSize(14);t.setMinHeight(d(44));t.setMinWidth(d(54));t.setPadding(d(10),0,d(10),0);
        t.setFilterTouchesWhenObscured(true);
        app.box(t,primary?app.INK:app.BG,23);
        t.setTextColor(primary?app.BG:app.INK);
        if(!primary)((GradientDrawable)t.getBackground()).setStroke(Math.max(1,d(1)),app.LINE);
        return t;
    }
    void fold(boolean value){
        if(app.deciding)return;
        collapsed=value;
        app.hideInput();
        render();
    }
    void updateMultiple(){
        JSONArray choices=new JSONArray(selected.get(page));
        if(!TextUtils.isEmpty(notes[page]))choices.put(notes[page]);
        answers[page]=choices.length()==0?null:choices;
        paint();
    }
    void render(){
        removeAllViews();rows.clear();custom=null;
        LinearLayout head=app.row(true);
        head.setGravity(Gravity.CENTER_VERTICAL);
        head.addView(new Glyph(app,"question",app.GRAY,20,32,null,null),d(32),d(44));
        String name=collapsed?"待回答 · 点此展开":"问题";
        if(answers.length>1)name+="   "+(page+1)+" / "+answers.length;
        head.addView(app.label(name,14,app.GRAY,false),app.flex());
        // The question card replaces the chat input while a question is open.
        stop=app.stopButton();
        if(collapsed){
            head.setOnClickListener(v->fold(false));
            head.addView(new Glyph(app,"chevron",app.GRAY,17,40,null,null),d(40),d(44));
            head.addView(stop,d(36),d(36));addView(head);paint();return;
        }
        if(page>0)head.addView(action("上一题",false,v->{if(!app.deciding){page--;render();}}));
        head.addView(new Glyph(app,"close",app.GRAY,18,44,"收起问题",v->fold(true)),d(44),d(44));
        head.addView(stop,d(36),d(36));
        addView(head);
        JSONObject q=questions.optJSONObject(page);
        boolean multiple=q.optBoolean("multiple");
        JSONArray descriptions=q.optJSONArray("descriptions");
        ScrollView viewport=new ScrollView(app){
            protected void onMeasure(int w,int h){
                int height=app.root.getHeight();
                if(height<=0)height=getResources().getDisplayMetrics().heightPixels;
                int cap=Math.max(d(64),Math.min((int)(height*.53),height-d(358)));
                if(MeasureSpec.getMode(h)!=MeasureSpec.UNSPECIFIED)cap=Math.min(cap,MeasureSpec.getSize(h));
                super.onMeasure(w,MeasureSpec.makeMeasureSpec(cap,MeasureSpec.AT_MOST));
            }
        };
        LinearLayout list=app.row(false);viewport.addView(list);addView(viewport);
        TextView title=app.label(q.optString("title")+(multiple?"（可多选）":""),16,app.INK,true);
        title.setPadding(d(9),d(5),d(9),d(12));list.addView(title);
        JSONArray options=q.optJSONArray("options");
        for(int i=0;i<options.length();i++){
            final int index=i;
            LinearLayout row=app.row(true);row.setGravity(Gravity.CENTER_VERTICAL);
            row.setMinimumHeight(d(48));row.setPadding(d(9),d(6),d(8),d(6));
            TextView number=app.label(String.valueOf(i+1),13,app.GRAY,false);
            number.setGravity(Gravity.CENTER);
            row.addView(number,d(25),d(25));
            TextView label=app.label(options.optString(i),15,app.INK,false);
            String detail=descriptions==null?"":descriptions.optString(i);
            LinearLayout words=app.row(false);words.setPadding(d(10),0,d(4),0);
            words.addView(label);
            if(!detail.isEmpty())words.addView(app.label(detail,13,app.GRAY,false));
            row.addView(words,app.flex());
            row.addView(new Glyph(app,multiple?"check":"arrow",app.INK,19,24,null,null),d(24),d(32));
            row.setFilterTouchesWhenObscured(true);
            row.setOnClickListener(v->{
                if(app.deciding)return;
                if(multiple){
                    Set<Integer> choices=selected.get(page);
                    if(!choices.add(index))choices.remove(index);
                    app.hideInput();updateMultiple();return;
                }
                if(custom!=null){custom.setText("");custom.clearFocus();}
                app.hideInput();answers[page]=index;paint();
            });
            rows.add(row);list.addView(row);
        }
        app.gap(this,6);app.divider(this);
        LinearLayout bar=app.row(true);bar.setGravity(Gravity.CENTER_VERTICAL);
        bar.setPadding(0,d(5),0,0);
        if(q.optBoolean("custom",true)){
            bar.addView(new Glyph(app,"pen",app.GRAY,17,25,null,null),d(25),d(40));
            custom=new EditText(app);custom.setBackground(null);custom.setTextSize(15);
            custom.setPadding(d(2),d(5),0,d(5));custom.setTextColor(app.INK);
            custom.setHintTextColor(app.GRAY);custom.setMaxLines(3);custom.setMinHeight(d(44));
            boolean compact=getResources().getConfiguration().screenWidthDp<360;
            custom.setHint(multiple?"补充回复":options.length()==0?"填写回复":compact?"自填回复":"或自行撰写回复");
            custom.setFilters(new InputFilter[]{new InputFilter.LengthFilter(2000)});
            if(multiple)custom.setText(notes[page]);
            else if(answers[page] instanceof String)custom.setText((String)answers[page]);
            custom.addTextChangedListener(new TextWatcher(){
                public void beforeTextChanged(CharSequence s,int start,int count,int after){}
                public void onTextChanged(CharSequence s,int start,int before,int count){}
                public void afterTextChanged(Editable s){
                    String text=s.toString().trim();
                    if(multiple){notes[page]=text;updateMultiple();return;}
                    answers[page]=text.isEmpty()?null:text;paint();
                }
            });
            bar.addView(custom,app.flex());
            bar.addView(new Glyph(app,"mic",app.INK,19,40,"语音输入",v->app.dictate(QuestionCard.this)),d(40),d(44));
        }else bar.addView(new Space(app),app.flex());
        bar.addView(action("跳过",false,v->advance(true)));
        bar.addView(new Space(app),d(6),1);
        submit=action(page==answers.length-1?"发送":"下一题",true,v->advance(false));
        bar.addView(submit);addView(bar);
        paint();
    }
    void paint(){
        app.paintStop(stop);
        if(collapsed)return;
        for(int i=0;i<rows.size();i++){
            LinearLayout row=rows.get(i);
            boolean chosen=selected.get(page).contains(i)||Integer.valueOf(i).equals(answers[page]);
            row.setSelected(chosen);app.box(row,chosen?app.SUB:app.BG,14);
            View number=row.getChildAt(0);app.box(number,chosen?app.MINT:app.SUB,6);
            ((GradientDrawable)number.getBackground()).setStroke(1,app.LINE);
            row.getChildAt(2).setVisibility(chosen?VISIBLE:INVISIBLE);
        }
        app.enable(submit,answers[page]!=null&&!app.deciding&&!app.stopping&&app.online());
    }
    void advance(boolean skip){
        if(app.questionCard!=this||app.deciding||app.stopping||!app.online()||(!skip&&answers[page]==null))return;
        if(skip){answers[page]=null;selected.get(page).clear();notes[page]=null;}
        app.hideInput();
        if(page+1<answers.length){page++;render();return;}
        JSONArray values=new JSONArray();
        for(Object value:answers)values.put(value==null?JSONObject.NULL:value);
        app.submitReview(request,null,values);
    }
}
