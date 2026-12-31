package local.lightlink;

import android.animation.*;
import android.graphics.*;
import android.graphics.drawable.GradientDrawable;
import android.text.*;
import android.view.*;
import android.view.animation.PathInterpolator;
import android.view.inputmethod.InputMethodManager;
import android.widget.*;
import java.util.*;
import org.json.*;

/** A single persistent overlay. Project and computer selectors expand in place. */
final class Sidebar extends FrameLayout {
    enum Fold { NONE, PROJECTS, CREATE, COMPUTERS }
    private final Main a;
    private final View shade;
    final LinearLayout panel,results;
    final ScrollView list;
    final EditText search;
    final TextView scope,machine,route;
    final Glyph projectArrow,computerArrow,compose,clear;
    final Tray top,bottom;
    private final PathInterpolator curve=new PathInterpolator(.32f,.04f,.26f,1);
    Fold fold=Fold.NONE;
    boolean opened;
    int limit=60;
    private String lastFilter="";
    private ComputerBook shownBook;
    private TextView liveDetails;
    private int color(String key){
        int[] colors=a.dark?new int[]{0xff7adbb7,0xff73b7ff,0xffffbe68,0xffff8ca7,0xffc2a7ff}:
                new int[]{0xff00766b,0xff0067cf,0xffa15e05,0xffbd2754,0xff6f48cf};
        return colors[Math.floorMod(key.hashCode(),colors.length)];
    }
    private int dp(int n){return a.dp(n);}
    private Glyph icon(String name,int size,int color,String label,OnClickListener action){
        return new Glyph(a,name,color,size,action==null?size:44,label,action);
    }
    private LinearLayout actionRow(OnClickListener listener){
        LinearLayout row=a.row(true);
        row.setMinimumHeight(dp(46));row.setOnClickListener(listener);
        row.setPadding(dp(10),dp(4),dp(8),dp(4));return row;
    }
    private void space(LinearLayout row,int w){row.addView(new Space(a),dp(w),1);}
    private void keyboardOff(){
        InputMethodManager ime=a.getSystemService(InputMethodManager.class);
        if(ime!=null)ime.hideSoftInputFromWindow(getWindowToken(),0);
        search.clearFocus();
    }
    private Glyph arrow(){
        Glyph glyph=icon("chevron",15,a.GRAY,null,null);
        a.box(glyph,a.SUB,12);return glyph;
    }
    Sidebar(Main activity){
        super(activity);a=activity;
        setVisibility(GONE);
        shade=new View(a);shade.setBackgroundColor(0x50091426);shade.setOnClickListener(v->back());
        addView(shade,-1,-1);
        panel=a.row(false);panel.setClickable(true);panel.setFocusableInTouchMode(true);
        GradientDrawable surface=new GradientDrawable();surface.setColor(a.BG);
        float r=dp(22);surface.setCornerRadii(new float[]{0,0,r,r,r,r,0,0});
        panel.setBackground(surface);panel.setElevation(dp(8));
        addView(panel,new LayoutParams(dp(340),-1,Gravity.LEFT));
        LinearLayout header=a.row(true);header.setPadding(dp(18),dp(6),dp(6),dp(4));
        LinearLayout switcher=a.row(true);switcher.setMinimumHeight(dp(48));
        switcher.setOnClickListener(v->expand(fold==Fold.NONE||fold==Fold.COMPUTERS?Fold.PROJECTS:Fold.NONE));
        scope=a.single("全部项目",21,a.INK,true);
        switcher.addView(scope,new LinearLayout.LayoutParams(-2,-2));
        space(switcher,6);projectArrow=arrow();switcher.addView(projectArrow,dp(22),dp(22));
        header.addView(switcher,new LinearLayout.LayoutParams(-2,-2,1));
        compose=icon("compose",22,a.ACCENT,"新建对话",v->create());
        header.addView(compose,dp(44),dp(48));
        header.addView(icon("close",20,a.INK,"收起侧栏",v->hide()),dp(44),dp(48));
        panel.addView(header);
        top=new Tray();panel.addView(top,-1,-2);
        LinearLayout find=a.row(true);a.box(find,a.SUB,14);
        find.setPadding(dp(11),0,0,0);
        find.addView(icon("search",19,a.GRAY,null,null),dp(20),dp(24));
        search=new EditText(a);search.setSingleLine(true);search.setTextSize(15);
        search.setHintTextColor(a.GRAY);search.setTextColor(a.INK);search.setBackground(null);
        search.setPadding(dp(7),0,0,0);search.setMinHeight(dp(44));search.setHint("搜索会话或项目");
        search.setImeOptions(android.view.inputmethod.EditorInfo.IME_ACTION_SEARCH);
        search.setOnEditorActionListener((v,id,e)->{keyboardOff();return true;});
        search.setOnFocusChangeListener((v,focus)->{if(focus)expand(Fold.NONE);});
        find.addView(search,a.flex());
        clear=icon("close",17,a.GRAY,"清除搜索",v->search.setText(""));
        clear.setVisibility(INVISIBLE);find.addView(clear,dp(42),dp(44));
        LinearLayout.LayoutParams flp=new LinearLayout.LayoutParams(-1,-2);
        flp.setMargins(dp(15),dp(4),dp(15),dp(10));panel.addView(find,flp);
        list=new ScrollView(a);results=a.row(false);
        results.setPadding(dp(10),0,dp(10),dp(10));list.addView(results);
        panel.addView(list,new LinearLayout.LayoutParams(-1,0,1));
        bottom=new Tray();panel.addView(bottom,-1,-2);a.divider(panel);
        LinearLayout foot=a.row(true);foot.setPadding(dp(16),dp(6),dp(10),dp(5));
        LinearLayout device=a.row(true);device.setMinimumHeight(dp(52));
        device.setOnClickListener(v->expand(fold==Fold.COMPUTERS?Fold.NONE:Fold.COMPUTERS));
        Glyph monitor=icon("monitor",20,a.INK,null,null);a.box(monitor,a.SUB,11);
        device.addView(monitor,dp(37),dp(37));space(device,10);
        LinearLayout names=a.row(false);machine=a.single("",14,a.INK,true);route=a.single("",12,a.GRAY,false);
        names.addView(machine);names.addView(route);device.addView(names,a.flex());
        computerArrow=arrow();computerArrow.setRotation(180);device.addView(computerArrow,dp(22),dp(22));
        foot.addView(device,a.flex());space(foot,10);
        foot.addView(icon(a.dark?"sun":"moon",21,a.INK,a.dark?"浅色模式":"深色模式",v->a.toggleTheme()),dp(44),dp(48));
        panel.addView(foot);
        search.addTextChangedListener(new TextWatcher(){
            public void beforeTextChanged(CharSequence s,int start,int count,int after){}
            public void onTextChanged(CharSequence s,int start,int before,int count){}
            public void afterTextChanged(Editable s){
                clear.setVisibility(s.length()==0?INVISIBLE:VISIBLE);
                limit=60;list.scrollTo(0,0);drawRows();
            }
        });
    }
    protected void onMeasure(int width,int height){
        int w=Math.min(dp(372),Math.round(MeasureSpec.getSize(width)*.88f));
        panel.getLayoutParams().width=w;
        int maxTitle=Math.max(dp(42),w-dp(152));
        if(scope.getMaxWidth()!=maxTitle)scope.setMaxWidth(maxTitle);
        super.onMeasure(width,height);
    }
    final class Tray extends ScrollView {
        final LinearLayout choices;
        ValueAnimator animator;
        float fraction;
        Tray(){
            super(Sidebar.this.a);
            choices=a.row(false);choices.setPadding(dp(5),dp(4),dp(5),dp(4));a.box(choices,a.SUB,16);
            setPadding(dp(12),0,dp(12),dp(7));addView(choices);setVisibility(GONE);
        }
        protected void onMeasure(int w,int h){
            int max=Math.min(dp(274),Sidebar.this.getMeasuredHeight()>0?Sidebar.this.getMeasuredHeight()*2/5:dp(248));
            super.onMeasure(w,MeasureSpec.makeMeasureSpec(Math.min(max,MeasureSpec.getSize(h)),MeasureSpec.AT_MOST));
            setMeasuredDimension(getMeasuredWidth(),Math.round(fraction*getMeasuredHeight()));
        }
        void reveal(boolean yes,boolean animate){
            if(animator!=null)animator.cancel();
            setImportantForAccessibility(yes?IMPORTANT_FOR_ACCESSIBILITY_AUTO:IMPORTANT_FOR_ACCESSIBILITY_NO_HIDE_DESCENDANTS);
            float end=yes?1:0;
            if(!animate||end==fraction){
                fraction=end;setAlpha(end);setVisibility(yes?VISIBLE:GONE);requestLayout();return;
            }
            setVisibility(VISIBLE);
            animator=ValueAnimator.ofFloat(fraction,end);animator.setDuration(265);animator.setInterpolator(curve);
            animator.addUpdateListener(v->{
                fraction=(float)v.getAnimatedValue();setAlpha(Math.min(1,fraction*2));
                if(fraction==0&&!yes)setVisibility(GONE);
                requestLayout();
            });animator.start();
        }
    }
    void show(Fold target){
        a.saveDraft();keyboardOff();
        boolean entering=!opened;
        opened=true;setVisibility(VISIBLE);panel.requestFocus();
        a.root.setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO_HIDE_DESCENDANTS);
        refresh(true);setFold(target,!entering);
        if(entering){
            panel.animate().cancel();shade.animate().cancel();
            shade.setAlpha(0);panel.setTranslationX(-Math.min(dp(372),getResources().getDisplayMetrics().widthPixels*.88f));
            panel.animate().translationX(0).setInterpolator(curve).setDuration(275).start();
            shade.animate().alpha(1).setDuration(205).start();
        }
        a.loadInbox();
    }
    void hide(){
        if(!opened)return;
        opened=false;keyboardOff();a.ui.removeCallbacks(a.inboxTick);
        a.root.setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_AUTO);
        panel.animate().translationX(-panel.getWidth()).setDuration(210).setInterpolator(curve).withEndAction(()->{
            if(!opened){setVisibility(GONE);setFold(Fold.NONE,false);}
        }).start();
        shade.animate().alpha(0).setDuration(205).start();
    }
    void back(){if(fold!=Fold.NONE)expand(Fold.NONE);else hide();}
    void expand(Fold target){setFold(target,true);}
    private void setFold(Fold target,boolean animate){
        if(target!=Fold.NONE){keyboardOff();panel.requestFocus();}
        fold=target;
        boolean projects=target==Fold.PROJECTS||target==Fold.CREATE,pc=target==Fold.COMPUTERS;
        if(projects){buildProjects();top.scrollTo(0,0);}
        if(pc){buildComputers();bottom.scrollTo(0,0);}
        top.reveal(projects,animate);bottom.reveal(pc,animate);
        projectArrow.animate().rotation(projects?180:0).setDuration(225).start();
        computerArrow.animate().rotation(pc?0:180).setDuration(225).start();
        updateScope();
    }
    private void updateScope(){
        JSONObject selected=a.projects.get(a.filter);
        scope.setText(fold==Fold.CREATE?"新对话的项目":selected==null?"全部项目":selected.optString("name"));
        search.setHint(selected==null?"搜索会话或项目":"搜索项目内的会话");
        a.enable(compose,a.online()&&!a.projects.isEmpty());
    }
    void create(){
        if(!a.online()||a.projects.isEmpty()){a.pop("请先连接电脑并开启项目");return;}
        if(!a.filter.isEmpty()&&opened)select(a.filter,"","新对话");
        else if(a.projects.size()==1)select(a.projects.keySet().iterator().next(),"","新对话");
        else if(opened)expand(fold==Fold.CREATE?Fold.NONE:Fold.CREATE);
        else show(Fold.CREATE);
    }
    void select(String key,String id,String title){
        if(a.sending){a.pop("正在发送，请稍候");return;}
        if(!a.online()){a.pop("电脑未连接");return;}
        if(!a.projects.containsKey(key)){a.pop("项目已停止共享");return;}
        if(!a.screen.equals("chat")||!key.equals(a.project)||!id.equals(a.tid)){
            a.saveDraft();a.openChat(key,id,title);
        }
        hide();
        if(id.isEmpty())a.focusDraft();
    }
    void pick(String key){
        if(fold==Fold.CREATE){
            if(!a.sending&&a.online()&&a.projects.containsKey(key)){a.filter=key;search.setText("");}
            select(key,"","新对话");return;
        }
        if(!key.equals(a.filter)){
            a.filter=key;lastFilter=key;search.setText("");
        }
        expand(Fold.NONE);
    }
    void clear(){
        shownBook=null;liveDetails=null;lastFilter="";limit=60;
        top.choices.removeAllViews();bottom.choices.removeAllViews();
        setFold(Fold.NONE,false);
        search.setText("");results.removeAllViews();list.scrollTo(0,0);
    }
    void refresh(boolean redraw){
        if(!opened)return;
        updateScope();
        machine.setText(a.machine);
        route.setText(a.statusLabel(a.connectionText()+(a.online()?"已连接":"")));
        route.setTextColor(a.online()?a.GRAY:a.statusColor());
        if(liveDetails!=null)liveDetails.setText(a.connectionDetails());
        if(fold==Fold.COMPUTERS&&(shownBook!=a.computers||redraw))buildComputers();
        if(redraw){
            if(!lastFilter.equals(a.filter)){lastFilter=a.filter;list.scrollTo(0,0);limit=60;}
            if(fold==Fold.PROJECTS||fold==Fold.CREATE)buildProjects();
            drawRows();
        }
    }
    private void buildProjects(){
        LinearLayout host=top.choices;host.removeAllViews();
        boolean create=fold==Fold.CREATE;
        ArrayList<String> keys=new ArrayList<>(a.projects.keySet());
        if(!create)keys.add(0,"");
        for(String key:keys){
            boolean all=key.isEmpty(),chosen=!create&&key.equals(a.filter);
            LinearLayout row=actionRow(v->pick(key));
            if(chosen)a.box(row,a.BG,13);
            Glyph mark=icon(all?"all":"folder",18,all?a.ACCENT:a.BG,null,null);
            if(!all)a.box(mark,color(key),8);
            row.addView(mark,dp(26),dp(26));space(row,9);
            String text=all?"全部项目":a.projects.get(key).optString("name");
            row.addView(a.single(text,15,chosen?a.ACCENT:a.INK,chosen),a.flex());
            if(create){
                if(a.drafts.get(a.computers.active().draftKey(key,""))!=null)row.addView(a.label("草稿  ",13,a.WARN,false));
                row.addView(icon("plus",17,a.ACCENT,null,null),dp(20),dp(24));
            }else{
                if(a.index.loaded){
                    int count=all?a.index.rows.size():a.index.counts.getOrDefault(key,0);
                    row.addView(a.label(String.valueOf(count),13,a.GRAY,false));space(row,8);
                }
                if(chosen)row.addView(icon("check",18,a.ACCENT,null,null),dp(20),dp(24));
                else space(row,20);
            }
            host.addView(row);
        }
    }
    private void buildComputers(){
        LinearLayout host=bottom.choices;host.removeAllViews();shownBook=a.computers;
        for(ComputerBook.Entry e:a.computers.entries.values()){
            boolean active=e.id.equals(a.computers.selected);
            LinearLayout row=actionRow(v->{
                if(active)expand(Fold.NONE);
                else a.change(a.computers.select(e.id));
            });
            if(active)a.box(row,a.BG,12);
            row.addView(icon("monitor",19,active?a.ACCENT:a.INK,null,null),dp(24),dp(24));space(row,10);
            LinearLayout detail=a.row(false);
            detail.addView(a.single(e.title(),15,active?a.ACCENT:a.INK,active));
            TextView details=a.label(active?a.connectionDetails():"点按切换  ·  "+e.shortId(),12,a.GRAY,false);
            detail.addView(details);
            if(active)liveDetails=details;
            row.addView(detail,a.flex());
            row.addView(icon("more",20,a.GRAY,"管理 "+e.title(),v->a.editComputer(e.id)),dp(42),dp(44));
            host.addView(row);
        }
        LinearLayout actions=a.row(true);
        LinearLayout scan=actionRow(v->a.requestScan());
        scan.addView(icon("scan",18,a.ACCENT,null,null),dp(23),dp(24));space(scan,6);
        scan.addView(a.single("添加电脑",14,a.ACCENT,true),a.flex());
        actions.addView(scan,a.flex());
        TextView retry=a.button("检查连接",false,v->{a.ping();a.loadInbox();});
        retry.setTextSize(13);actions.addView(retry);host.addView(actions);
        try{
            TextView ver=a.label("轻连 Android  "+a.getPackageManager().getPackageInfo(a.getPackageName(),0).versionName,12,a.GRAY,false);
            ver.setGravity(Gravity.CENTER);host.addView(ver,-1,dp(28));
        }catch(android.content.pm.PackageManager.NameNotFoundException ignored){}
    }
    private void notice(String text){
        TextView msg=a.label(text,14,a.GRAY,false);
        msg.setPadding(dp(10),dp(13),dp(10),dp(10));results.addView(msg);
    }
    void drawRows(){
        results.removeAllViews();
        if(!a.online()){
            notice(a.state==Main.Connection.CHECKING?"正在连接 "+a.machine+"…":a.connectionDetails());
            if(a.state!=Main.Connection.CHECKING)results.addView(a.button("切换电脑",false,v->expand(Fold.COMPUTERS)));
            return;
        }
        if(a.projects.isEmpty()){notice("请在电脑端开启「在手机端显示」");return;}
        if(!a.index.problem.isEmpty())notice(a.index.problem);
        if(!a.index.loaded){if(a.index.problem.isEmpty())notice("正在同步会话…");return;}
        String term=search.getText().toString().trim();
        List<JSONObject> rows=a.index.visible(a.projects,a.filter,term);
        TextView heading=a.label(term.isEmpty()?a.filter.isEmpty()?"最近会话":"项目会话":"搜索结果",13,a.GRAY,false);
        heading.setPadding(dp(9),dp(3),0,dp(7));results.addView(heading);
        if(rows.isEmpty()){
            notice(term.isEmpty()?"还没有会话":"没有匹配的会话");
            results.addView(term.isEmpty()?a.button("新建对话",false,v->create()):a.button("清除搜索",false,v->search.setText("")));
            return;
        }
        int count=0;boolean rule=false;
        for(JSONObject item:rows){
            if(++count>limit){
                results.addView(a.button("显示更多会话",false,v->{limit+=60;drawRows();}));break;
            }
            String key=item.optString("projectId"),id=item.optString("id"),name=item.optString("title","新对话");
            boolean active=key.equals(a.project)&&id.equals(a.tid);
            if(!active&&rule)a.divider(results);
            rule=!active;
            LinearLayout card=a.row(false);
            card.setPadding(dp(10),dp(10),dp(10),dp(10));
            if(active)a.box(card,a.MINT,13);
            LinearLayout head=a.row(true);
            head.addView(a.single(name,16,active?a.ACCENT:a.INK,true),a.flex());
            long ts=item.optLong("updated")*1000;
            String date=android.text.format.DateFormat.format(android.text.format.DateUtils.isToday(ts)?"HH:mm":"MM-dd",ts).toString();
            head.addView(a.label("  "+date,12,a.GRAY,false));card.addView(head);a.gap(card,4);
            LinearLayout meta=a.row(true);
            if(a.filter.isEmpty()){
                TextView tag=a.single(a.projects.get(key).optString("name"),13,color(key),false);
                tag.setMaxWidth(dp(92));meta.addView(tag);space(meta,7);
            }
            String saved=a.drafts.get(a.computers.active().draftKey(key,id));
            String text=item.optString("preview").replace('\n',' ').trim();
            if(saved!=null){
                meta.addView(a.label("草稿  ",13,a.WARN,false));text=saved;
            }else if(item.optBoolean("busy"))text="正在回复…";
            else if(text.isEmpty()||name.equals(text))text=a.assistantName(key)+" 对话";
            meta.addView(a.single(text,13,a.GRAY,false),a.flex());
            card.addView(meta);card.setOnClickListener(v->select(key,id,name));results.addView(card);
        }
    }
}
