package local.lightlink;

import android.Manifest;
import android.app.Activity;
import android.app.Dialog;
import android.app.AlertDialog;
import android.content.pm.PackageManager;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.graphics.*;
import android.graphics.drawable.GradientDrawable;
import android.hardware.Camera;
import android.os.*;
import android.view.*;
import android.widget.*;
import android.text.*;
import java.util.concurrent.*;
import java.util.*;
import org.json.*;
import com.google.zxing.*;
import com.google.zxing.common.HybridBinarizer;
import com.google.zxing.qrcode.QRCodeReader;

@SuppressWarnings("deprecation")
public final class Main extends Activity {
    int INK,ACCENT,GRAY,BG,MINT,SUB,LINE,PRIMARY,ON,USER,GOOD,WARN,ALERT;
    boolean dark;
    String filter="";
    LinearLayout chips;
    void palette(){
        int night=getResources().getConfiguration().uiMode & android.content.res.Configuration.UI_MODE_NIGHT_MASK;
        dark=getPreferences(0).getBoolean("dark",night==android.content.res.Configuration.UI_MODE_NIGHT_YES);
        INK=dark?0xffebeff9:0xff22233e; ACCENT=dark?0xffb1c4ff:0xff414bcb;
        GRAY=dark?0xffa2aec4:0xff67687a; BG=dark?0xff161b25:0xfffffefa;
        MINT=dark?0xff283248:0xffeeeffe; SUB=dark?0xff11161f:0xfff6f5f0;
        LINE=dark?0xff30394b:0xffe9e7e3;PRIMARY=dark?0xffaec2ff:0xff464ed0;
        ON=dark?0xff131c36:Color.WHITE;USER=dark?0xff2b3a58:0xffe9eafd;
        GOOD=dark?0xff62e7bb:0xff128461; WARN=dark?0xffffad95:0xffa43728;
        ALERT=dark?0xff452b24:0xffffefe9;
        setTheme(dark?android.R.style.Theme_Material_NoActionBar:android.R.style.Theme_Material_Light_NoActionBar);
        getWindow().setStatusBarColor(BG);getWindow().setNavigationBarColor(BG);
        getWindow().getDecorView().setSystemUiVisibility(dark?0:View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR|View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR);
    }
    AlertDialog.Builder dialog(){
        return new AlertDialog.Builder(this,dark?AlertDialog.THEME_DEVICE_DEFAULT_DARK:AlertDialog.THEME_DEVICE_DEFAULT_LIGHT);
    }
    ExecutorService net=Executors.newSingleThreadExecutor();
    ExecutorService heartbeat=Executors.newSingleThreadExecutor();
    final Handler ui=new Handler(Looper.getMainLooper());
    final DraftBook drafts=new DraftBook();
    String resumeProject="",resumeThread="",resumeTitle="",resumeFilter="";
    TextView receiptNote;
    TextView jump;
    final List<String> rendered=new ArrayList<>();
    final Link.Transcript transcript=new Link.Transcript();
    String listQuery="";
    int listY, listLimit=60;
    boolean listSearching;
    boolean awaitingReceipt;
    volatile Link link;
    ComputerBook computers=ComputerBook.empty();
    final Map<String,Bundle> positions=new HashMap<>();
    Dialog sheet;
    TextView sheetStatus,sheetTitle;
    boolean saveWarning;
    volatile int generation;
    String tid="", screen="", last="", version="";
    boolean fastSync;
    TextView info, send, badge, banner, newChat, deviceName, headline;
    EditText search;
    JSONArray threads;
    int shownLimit=60;
    final Map<String,JSONObject> projects=new LinkedHashMap<>();
    String project="", machine="我的电脑", title="";
    enum Connection { CHECKING, ONLINE, OFFLINE, EXPIRED, UPDATE }
    Connection state=Connection.CHECKING;
    boolean checking,busy,loaded;
    final Runnable ping=()->ping();
    LinearLayout root, body;
    ScrollView scroll;
    EditText draft;
    boolean sending, polling, visible;
    Camera camera;
    SurfaceView preview;
    long lastScan;
    final Runnable refresh=()->refresh();

    int dp(int v){return (int)(v*getResources().getDisplayMetrics().density+.5f);}
    LinearLayout row(boolean horizontal){
        LinearLayout l=new LinearLayout(this);
        l.setOrientation(horizontal?LinearLayout.HORIZONTAL:LinearLayout.VERTICAL);
        if(horizontal)l.setGravity(Gravity.CENTER_VERTICAL);
        return l;
    }
    void box(View v,int color,int radius){
        GradientDrawable g=new GradientDrawable();
        g.setColor(color); g.setCornerRadius(dp(radius)); v.setBackground(g);
    }
    TextView label(String s,int size,int color,boolean bold){
        TextView t=new TextView(this);
        t.setText(s); t.setTextSize(size); t.setTextColor(color); t.setLineSpacing(dp(3),1f);
        if(bold)t.setTypeface(Typeface.DEFAULT_BOLD);
        return t;
    }
    TextView button(String text,boolean filled,View.OnClickListener click){
        TextView t=label(text,15,filled?ON:ACCENT,true);
        t.setGravity(Gravity.CENTER); t.setPadding(dp(15),dp(10),dp(15),dp(10));t.setMinHeight(dp(48));
        box(t,filled?PRIMARY:MINT,13); t.setOnClickListener(click);return t;
    }
    void gap(LinearLayout l,int h){l.addView(new Space(this),-1,dp(h));}
    void pop(String s){Toast.makeText(this,s,Toast.LENGTH_LONG).show();}
    void reset(String name){
        generation++; screen=name; last=version=""; polling=false;loaded=false;busy=false;
        rendered.clear();transcript.clear();
        ui.removeCallbacks(refresh); ui.removeCallbacks(ping);stopCam(); preview=null;
        root=row(false);root.setBackgroundColor(BG);
        root.setPadding(dp(17),dp(6),dp(17),dp(12)); setContentView(root);
    }
    TextView single(String value,int size,int color,boolean bold){
        TextView t=label(value,size,color,bold);
        t.setSingleLine(true);t.setEllipsize(TextUtils.TruncateAt.END);return t;
    }
    LinearLayout.LayoutParams flex(){return new LinearLayout.LayoutParams(0,-2,1);}
    View icon(String kind,String desc,View.OnClickListener tap){
        View icon=new View(this){
            protected void onDraw(Canvas c){
                Paint p=new Paint(Paint.ANTI_ALIAS_FLAG);p.setColor(INK);p.setStyle(Paint.Style.STROKE);
                p.setStrokeWidth(1.8f);p.setStrokeCap(Paint.Cap.ROUND);p.setStrokeJoin(Paint.Join.ROUND);
                c.translate(getWidth()/2f,getHeight()/2f);c.scale(dp(24)/24f,dp(24)/24f);
                if(kind.equals("search")){c.drawCircle(-2,-2,6.8f,p);c.drawLine(3,3,8,8,p);}
                else if(kind.equals("projects")){
                    Path f=new Path();f.moveTo(-9,-6);f.lineTo(-3,-6);f.lineTo(0,-3);
                    f.lineTo(9,-3);f.lineTo(9,7);f.lineTo(-9,7);f.close();c.drawPath(f,p);
                    c.drawLine(1,-7,7,-7,p);
                }else if(dark){
                    c.drawCircle(0,0,4,p);
                    for(int i=0;i<8;i++){c.drawLine(0,7,0,9,p);c.rotate(45);}
                }else{
                    Path m=new Path();m.moveTo(-1,-9);m.cubicTo(-14,-6,-9,13,4,8);
                    m.quadTo(8,6,9,2);m.cubicTo(0,5,-5,-4,-1,-9);c.drawPath(m,p);
                }
            }
        };
        icon.setContentDescription(desc);icon.setOnClickListener(tap);
        icon.setLayoutParams(new LinearLayout.LayoutParams(dp(44),dp(48)));return icon;
    }
    void header(boolean chat){
        LinearLayout top=row(true);
        if(chat){
            TextView back=label("‹",32,INK,false);back.setContentDescription("返回会话列表");
            back.setOnClickListener(v->back());top.addView(back,dp(40),dp(48));
        }else{
            ImageView logo=new ImageView(this);logo.setImageResource(getApplicationInfo().icon);
            top.addView(logo,dp(29),dp(29));top.addView(new Space(this),dp(9),1);
        }
        deviceName=single(machine,16,INK,true);deviceName.setMinHeight(dp(48));
        deviceName.setGravity(Gravity.CENTER_VERTICAL);deviceName.setOnClickListener(v->connectionMenu());
        top.addView(deviceName,flex());
        badge=label("",13,GRAY,true);badge.setMinHeight(dp(48));badge.setGravity(Gravity.CENTER);
        badge.setOnClickListener(v->connectionMenu());top.addView(badge);root.addView(top);
        banner=label("",14,WARN,true);box(banner,ALERT,12);
        banner.setPadding(dp(13),dp(10),dp(13),dp(10));
        banner.setOnClickListener(v->connectionMenu());root.addView(banner);
        if(chat){
            headline=single(title,15,GRAY,true);root.addView(headline);
        }else{
            LinearLayout tools=row(true);tools.addView(label("会话",27,INK,true),flex());
            tools.addView(icon("theme",dark?"浅色模式":"深色模式",v->{
                getPreferences(0).edit().putBoolean("dark",!dark).apply();
                rememberList();palette();list();
            }));
            tools.addView(icon("search","搜索会话",v->{
                if(search.getVisibility()==View.VISIBLE){search.setText("");search.setVisibility(View.GONE);}
                else{search.setVisibility(View.VISIBLE);search.requestFocus();
                    getSystemService(android.view.inputmethod.InputMethodManager.class).showSoftInput(search,0);}
            }));
            tools.addView(icon("projects","切换项目",v->chooseProject(false)));
            root.addView(tools);gap(root,6);
            search=new EditText(this);search.setSingleLine(true);search.setTextSize(15);
            search.setHint("搜索会话或项目");search.setTextColor(INK);search.setHintTextColor(GRAY);
            box(search,SUB,14);search.setPadding(dp(15),dp(10),dp(15),dp(10));
            search.addTextChangedListener(new TextWatcher(){
                public void beforeTextChanged(CharSequence s,int start,int count,int after){}
                public void onTextChanged(CharSequence s,int start,int before,int count){}
                public void afterTextChanged(Editable s){shownLimit=60;if(threads!=null)drawThreads();}
            });
            search.setVisibility(View.GONE);root.addView(search);
            HorizontalScrollView strip=new HorizontalScrollView(this);
            strip.setHorizontalScrollBarEnabled(false);
            chips=row(true);strip.addView(chips);root.addView(strip);
            drawChips();gap(root,9);divider(root);
        }
        info=label("",13,GRAY,false);root.addView(info);
        scroll=new ScrollView(this);body=row(false);scroll.addView(body);
        if(chat){
            FrameLayout viewport=new FrameLayout(this);
            viewport.addView(scroll,new FrameLayout.LayoutParams(-1,-1));
            jump=button("↓  最新消息",false,v->scroll.smoothScrollTo(0,body.getHeight()));
            jump.setTextSize(13);jump.setVisibility(View.GONE);jump.setElevation(dp(3));
            FrameLayout.LayoutParams lp=new FrameLayout.LayoutParams(-2,-2,Gravity.BOTTOM|Gravity.END);
            lp.setMargins(0,0,dp(4),dp(6));viewport.addView(jump,lp);
            root.addView(viewport,new LinearLayout.LayoutParams(-1,0,1));
            scroll.setOnScrollChangeListener((v,x,y,oldX,oldY)->{
                if(v==scroll)updateJump();
            });
        }else root.addView(scroll,new LinearLayout.LayoutParams(-1,0,1));
        gap(root,9);
    }
    void divider(LinearLayout parent){
        View line=new View(this);line.setBackgroundColor(LINE);parent.addView(line,-1,dp(1));
    }
    void drawChips(){
        chips.removeAllViews();
        ArrayList<String> keys=new ArrayList<>(projects.keySet());keys.add(0,"");
        for(String key:keys){
            boolean chosen=filter.equals(key);
            TextView chip=single(key.isEmpty()?"全部":projects.get(key).optString("name"),14,chosen?ON:GRAY,chosen);
            chip.setMaxWidth(dp(190));chip.setPadding(dp(12),dp(8),dp(12),dp(8));box(chip,chosen?PRIMARY:SUB,11);
            chip.setOnClickListener(v->selectFilter(key));chips.addView(chip);
            chips.addView(new Space(this),dp(7),1);
            if(chosen)chip.post(()->chip.requestRectangleOnScreen(new Rect(0,0,chip.getWidth(),chip.getHeight()),true));
        }
    }
    public void onCreate(Bundle b){
        super.onCreate(b);palette();
        loadComputers(b);
    }
    void loadComputers(Bundle b){
        try{
            String value=PairVault.load(getPreferences(0));
            computers=ComputerBook.load(value,getPreferences(0).getString("pair",""));
            if(value.startsWith("LC1|")||getPreferences(0).contains("link"))persist(computers);
            if(b!=null&&computers.active()!=null&&computers.selected.equals(b.getString("pair",""))){
                try{drafts.restore(b.getString("drafts","[]"));}catch(JSONException invalid){drafts.clear();}
                Bundle saved=b.getBundle("positions");
                if(saved!=null)for(String id:computers.entries.keySet()){
                    Bundle pos=saved.getBundle(id);
                    if(pos!=null)positions.put(id,pos);
                }
            }
            activate();
        }catch(Exception e){
            reset("locked");root.setGravity(Gravity.CENTER_VERTICAL);
            root.addView(label("无法读取配对记录",23,INK,true));gap(root,12);
            root.addView(label("请先解锁手机再重试。原来的电脑列表仍保留在手机上。",15,GRAY,false));gap(root,22);
            root.addView(button("重试",true,v->loadComputers(b)));gap(root,12);
            root.addView(button("重置配对记录",false,v->dialog().setTitle("清空手机上的所有配对？")
                    .setMessage("每台电脑都需要解除配对后重新扫码。电脑上的对话不会删除。")
                    .setNegativeButton("取消",null).setPositiveButton("清空配对",(d,i)->{
                        if(getPreferences(0).edit().remove("sealed").remove("link").remove("pair").commit()){
                            computers=ComputerBook.empty();positions.clear();drafts.clear();welcome();
                        }else pop("无法清空配对，请检查手机存储");
                    }).show()));
        }
    }
    boolean persist(ComputerBook next){
        try{
            PairVault.save(getPreferences(0),next.snapshot(),next.selected);
            computers=next;saveWarning=false;return true;
        }catch(Exception failure){
            if(!saveWarning)
                pop("电脑列表未保存，请检查手机存储");
            saveWarning=true;return false;
        }
    }
    void saveDraft(){
        if(screen.equals("chat")&&draft!=null)drafts.put(draftKey(),draft.getText().toString());
    }
    void rememberPosition(){
        if(!connectedPage()||computers.active()==null)return;
        saveDraft();
        Bundle pos=new Bundle();
        pos.putString("filter",resumeFilter.isEmpty()?filter:resumeFilter);
        if(screen.equals("chat")||!resumeProject.isEmpty()){
            boolean chat=screen.equals("chat");
            pos.putString("project",chat?project:resumeProject);
            pos.putString("thread",chat?tid:resumeThread);
            pos.putString("title",chat?title:resumeTitle);
        }
        positions.put(computers.selected,pos);
    }
    protected void onSaveInstanceState(Bundle state){
        super.onSaveInstanceState(state);
        if(computers.active()==null)return;
        rememberPosition();
        state.putString("pair",computers.selected);
        Bundle saved=new Bundle();
        for(Map.Entry<String,Bundle> item:positions.entrySet())saved.putBundle(item.getKey(),item.getValue());
        state.putBundle("positions",saved);
        try{state.putString("drafts",drafts.snapshot());}catch(JSONException ignored){}
    }
    void detach(){
        // Delayed callbacks must never reach a new screen, even after switching A → B → A.
        generation++;link=null;
        ui.removeCallbacks(refresh);ui.removeCallbacks(ping);
        net.shutdown();heartbeat.shutdownNow();
        net=Executors.newSingleThreadExecutor();heartbeat=Executors.newSingleThreadExecutor();
        projects.clear();threads=null;project=tid=title=filter=listQuery="";
        listY=0;listLimit=60;listSearching=false;
        checking=fastSync=sending=awaitingReceipt=false;
        state=Connection.CHECKING;
        resumeProject=resumeThread=resumeTitle=resumeFilter="";
        draft=search=null;scroll=null;body=chips=null;
        receiptNote=jump=send=badge=banner=newChat=deviceName=headline=info=null;
    }
    void activate()throws Exception{
        ComputerBook.Entry entry=computers.active();
        if(entry==null){welcome();return;}
        link=new Link(entry.saved);machine=entry.title();
        Bundle pos=positions.get(entry.id);
        if(pos!=null){
            resumeFilter=pos.getString("filter","");
            resumeProject=pos.getString("project","");
            resumeThread=pos.getString("thread","");
            resumeTitle=pos.getString("title","");
        }
        list();
    }
    void change(ComputerBook next){
        ComputerBook old=computers;
        boolean switchPC=!next.selected.equals(old.selected);
        if(switchPC)rememberPosition();
        saveWarning=false;
        if(!persist(next)){
            if(screen.equals("pair")){
                pop("新增配对未保存，请在这台电脑解除配对后重试");cancelScan();
            }
            return;
        }
        for(String id:old.entries.keySet())if(!next.entries.containsKey(id)){
            drafts.forget(id);positions.remove(id);
        }
        if(switchPC){
            detach();
            try{activate();}catch(Exception failure){loadComputers(null);}
        }else{
            machine=computers.active().title();paintStatus();
        }
    }
    void requestScan(){
        if(checkSelfPermission(Manifest.permission.CAMERA)!=PackageManager.PERMISSION_GRANTED)
            requestPermissions(new String[]{Manifest.permission.CAMERA},1);
        else scan();
    }
    void cancelScan(){
        try{activate();}catch(Exception failure){loadComputers(null);}
    }
    void welcome(){
        reset("welcome");
        root.setGravity(Gravity.CENTER_VERTICAL);
        ImageView icon=new ImageView(this);icon.setImageResource(getApplicationInfo().icon);
        root.addView(icon,dp(76),dp(76));gap(root,22);
        root.addView(label("轻连",36,INK,true));gap(root,8);
        root.addView(label("在手机上继续电脑里的 Codex 对话",18,GRAY,false));gap(root,36);
        root.addView(label("1   电脑运行 LightLink.exe，添加项目\n2   首次配对时连接同一局域网\n3   扫描电脑管理页上的二维码",16,INK,false));gap(root,28);
        root.addView(button("扫码连接电脑",true,v->requestScan()));
    }
    public void onRequestPermissionsResult(int code,String[] permissions,int[] grants){
        if(code==1 && grants.length>0 && grants[0]==PackageManager.PERMISSION_GRANTED)scan();
        else pop("需要相机权限来扫描配对码");
    }
    void scan(){
        rememberPosition();detach();
        reset("scan");root.addView(label("扫描配对码",26,INK,true));gap(root,8);
        root.addView(label("只扫描自己电脑上生成的轻连二维码",14,GRAY,false));gap(root,16);
        preview=new SurfaceView(this);
        root.addView(preview,new LinearLayout.LayoutParams(-1,0,1));
        preview.getHolder().addCallback(new SurfaceHolder.Callback(){
            public void surfaceCreated(SurfaceHolder h){startCam();}
            public void surfaceChanged(SurfaceHolder h,int f,int w,int d){}
            public void surfaceDestroyed(SurfaceHolder h){stopCam();}
        });
        gap(root,15); root.addView(button("取消",false,v->cancelScan()));
    }
    void startCam(){
        if(!visible||camera!=null||preview==null||!preview.getHolder().getSurface().isValid())return;
        try{
            camera=Camera.open();Camera.Parameters p=camera.getParameters();
            if(p.getSupportedFocusModes().contains(Camera.Parameters.FOCUS_MODE_CONTINUOUS_PICTURE))
                p.setFocusMode(Camera.Parameters.FOCUS_MODE_CONTINUOUS_PICTURE);
            camera.setParameters(p);camera.setDisplayOrientation(90);camera.setPreviewDisplay(preview.getHolder());
            camera.setPreviewCallback((bytes,cam)->{
                long now=SystemClock.elapsedRealtime();
                if(cam!=camera || now-lastScan<320)return;
                lastScan=now;
                Camera.Size size=cam.getParameters().getPreviewSize();
                try{
                    PlanarYUVLuminanceSource src=new PlanarYUVLuminanceSource(bytes,size.width,size.height,0,0,size.width,size.height,false);
                    String raw=new QRCodeReader().decode(new BinaryBitmap(new HybridBinarizer(src))).getText();
                    if(!raw.startsWith("LC1|")||raw.contains("\n")||raw.contains("\r"))return;
                    cam.setPreviewCallback(null);
                    ui.post(()->{if("scan".equals(screen))pair(raw);});
                }catch(ReaderException ignored){}
            });
            camera.startPreview();
        }catch(Exception e){stopCam();pop("无法启动相机");ui.post(()->{if(screen.equals("scan"))cancelScan();});}
    }
    void stopCam(){
        if(camera!=null){camera.setPreviewCallback(null);camera.stopPreview();camera.release();camera=null;}
    }
    void pair(String raw){
        reset("pair");root.setGravity(Gravity.CENTER);root.addView(label("正在验证电脑…",20,ACCENT,true));
        int g=generation;
        net.execute(()->{
            try{
                Link pending=new Link(raw);
                String key=pending.post("pair",new JSONObject()).getString("token");
                String saved=raw.substring(0,raw.lastIndexOf('|')+1)+key;
                Link next=new Link(saved);
                ui.post(()->{if(g==generation)change(computers.add(next));});
            }catch(Exception e){ui.post(()->{if(g==generation){pop(error(e));cancelScan();}});}
        });
    }

    String error(Exception e){
        if(e instanceof Link.Rejected)return e.getMessage();
        return "无法连接电脑，请检查网络和配对状态";
    }
    boolean connectedPage(){return screen.equals("list")||screen.equals("chat");}
    boolean online(){return state==Connection.ONLINE;}
    String projectName(){
        JSONObject p=projects.get(project);
        return p==null?"未共享项目":p.optString("name");
    }
    String draftKey(){return computers.active().draftKey(project,tid);}
    void enable(View button, boolean ready){
        button.setEnabled(ready);button.setAlpha(ready?1f:.45f);
    }
    void closeSheet(){
        sheetStatus=sheetTitle=null;
        if(sheet!=null){sheet.dismiss();sheet=null;}
    }
    LinearLayout sheet(String title){
        closeSheet();
        Dialog panel=new Dialog(this);
        sheet=panel;
        panel.requestWindowFeature(Window.FEATURE_NO_TITLE);
        panel.setCanceledOnTouchOutside(true);
        panel.setOnDismissListener(d->{if(sheet==panel){sheet=null;sheetStatus=sheetTitle=null;}});
        ScrollView viewport=new ScrollView(this){
            protected void onMeasure(int width,int height){
                int cap=(int)(getResources().getDisplayMetrics().heightPixels*.82f);
                if(MeasureSpec.getMode(height)!=MeasureSpec.UNSPECIFIED)cap=Math.min(cap,MeasureSpec.getSize(height));
                super.onMeasure(width,MeasureSpec.makeMeasureSpec(cap,MeasureSpec.AT_MOST));
            }
        };
        LinearLayout content=row(false);
        content.setPadding(dp(18),dp(10),dp(18),dp(20));
        LinearLayout head=row(true);head.addView(label(title,22,INK,true),flex());
        TextView done=label("关闭",15,ACCENT,true);done.setGravity(Gravity.CENTER);
        done.setOnClickListener(v->closeSheet());head.addView(done,dp(52),dp(48));
        content.addView(head);gap(content,8);
        viewport.addView(content);box(viewport,BG,22);viewport.setClipToOutline(true);
        panel.setContentView(viewport);
        Window window=panel.getWindow();
        window.setBackgroundDrawable(new android.graphics.drawable.ColorDrawable(Color.TRANSPARENT));
        window.setGravity(Gravity.BOTTOM);window.setDimAmount(.38f);
        window.setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE);
        panel.show();window.setLayout(-1,-2);
        return content;
    }
    void updateSheetStatus(){
        String route;
        if(online()){
            Remote active=link.remote;
            String kind=active!=null&&active.direct()?"自建中转":"远程中转";
            route=link.away?kind:active==null?"局域网":"局域网 · 已配置"+kind;
            route+=" · "+link.latency+" ms";
        }else if(state==Connection.OFFLINE)route="已断开，正在重连";
        else if(state==Connection.EXPIRED)route="配对已失效";
        else if(state==Connection.UPDATE)route="请更新电脑端";
        else route="正在连接…";
        sheetTitle.setText(machine);
        sheetStatus.setText(route);
        sheetStatus.setTextColor(online()?GOOD:state==Connection.CHECKING?GRAY:WARN);
    }
    void connectionMenu(){
        if(!connectedPage())return;
        LinearLayout content=sheet("我的电脑");
        ArrayList<ComputerBook.Entry> rows=new ArrayList<>(computers.entries.values());
        rows.remove(computers.active());rows.add(0,computers.active());
        for(ComputerBook.Entry entry:rows){
            boolean current=entry==computers.active();
            LinearLayout card=row(true);box(card,current?MINT:SUB,15);
            card.setPadding(dp(14),dp(11),dp(5),dp(11));
            LinearLayout detail=row(false);
            LinearLayout line=row(true);
            TextView name=single(entry.title(),16,INK,true);
            if(current)sheetTitle=name;
            line.addView(name,flex());
            if(current)line.addView(label("  当前",13,ACCENT,true));
            detail.addView(line);gap(detail,3);
            if(current){
                sheetStatus=label("",13,GRAY,false);updateSheetStatus();
                detail.addView(sheetStatus);
            }else{
                detail.addView(single("点按切换  ·  "+entry.shortId(),13,GRAY,false));
                card.setOnClickListener(v->{closeSheet();change(computers.select(entry.id));});
            }
            card.addView(detail,flex());
            TextView more=label("•••",16,GRAY,true);more.setGravity(Gravity.CENTER);
            more.setContentDescription("管理 "+entry.title());
            more.setOnClickListener(v->editComputer(entry.id));
            card.addView(more,dp(48),dp(48));content.addView(card);gap(content,9);
        }
        if(sending){
            content.addView(label("正在发送，切换电脑后将保留草稿，切回时核对发送结果。",13,GRAY,false));
            gap(content,6);
        }
        gap(content,6);content.addView(button("＋   扫码添加电脑",true,v->{closeSheet();requestScan();}));
        gap(content,9);content.addView(button("检查当前连接",false,v->{closeSheet();ping();if(online())refresh();}));
        try{
            String versionName=getPackageManager().getPackageInfo(getPackageName(),0).versionName;
            TextView build=label("轻连 Android  "+versionName,12,GRAY,false);
            build.setGravity(Gravity.CENTER);gap(content,12);content.addView(build);
        }catch(PackageManager.NameNotFoundException ignored){}
    }
    void editComputer(String id){
        ComputerBook.Entry entry=computers.entries.get(id);
        LinearLayout content=sheet("管理电脑");
        content.addView(label((entry.name.isEmpty()?"电脑":entry.name)+"  ·  "+entry.shortId(),14,GRAY,false));
        gap(content,18);
        EditText alias=new EditText(this);
        alias.setSingleLine(true);alias.setHint("备注名，留空使用电脑名称");
        alias.setTextSize(16);alias.setHintTextColor(GRAY);alias.setTextColor(INK);
        alias.setPadding(dp(14),dp(12),dp(14),dp(12));box(alias,SUB,12);
        alias.setFilters(new InputFilter[]{new InputFilter.LengthFilter(32)});
        alias.setText(entry.alias);alias.setSelection(alias.length());content.addView(alias);
        gap(content,16);
        content.addView(button("保存备注",true,v->{
            change(computers.rename(id,alias.getText().toString()));connectionMenu();
        }));gap(content,10);
        TextView forget=button("忘记这台电脑",false,v->confirmRemoval(id));
        forget.setTextColor(WARN);box(forget,ALERT,13);content.addView(forget);
    }
    void confirmRemoval(String id){
        ComputerBook.Entry entry=computers.entries.get(id);
        LinearLayout content=sheet("忘记这台电脑？");
        content.addView(label(entry.title()+"  ·  "+entry.shortId(),17,INK,true));gap(content,10);
        content.addView(label("仅清除此手机上与这台电脑的配对和草稿。电脑上的对话会保留。若要撤销授权或重新扫码，请在电脑端点「解除配对」。",15,GRAY,false));
        gap(content,18);LinearLayout buttons=row(true);
        buttons.addView(button("取消",false,v->connectionMenu()),flex());
        buttons.addView(new Space(this),dp(10),1);
        TextView forget=button("确认忘记",false,v->{closeSheet();change(computers.remove(id));});
        forget.setTextColor(WARN);box(forget,ALERT,13);buttons.addView(forget,flex());
        content.addView(buttons);
    }
    void paintStatus(){
        if(!connectedPage())return;
        boolean chat=screen.equals("chat"),known=projects.containsKey(project);
        deviceName.setText(machine);
        deviceName.setContentDescription(machine+"，切换电脑");
        String text="连接中",alert="";
        if(online())text=link.away?"远程":"局域网";
        if(state==Connection.OFFLINE){
            text="已断开";alert="电脑连接已断开，正在自动重连。点此重试或切换电脑。";
        }else if(state==Connection.EXPIRED){
            text="配对失效";alert="电脑已解除配对，请点此扫码添加或切换电脑。";
        }else if(state==Connection.UPDATE){
            text="版本不兼容";alert="请更新电脑端，再扫描新的配对码。";
        }else if(online()&&chat&&!known)alert="该项目已停止共享，请返回会话列表。";
        badge.setText("●  "+text+"  ▾");
        if(sheetStatus!=null)updateSheetStatus();
        badge.setTextColor(online()?GOOD:state==Connection.CHECKING?GRAY:WARN);
        banner.setText(alert);banner.setVisibility(alert.isEmpty()?View.GONE:View.VISIBLE);
        if(chat){
            headline.setVisibility(known?View.VISIBLE:View.GONE);
            if(known)headline.setText(projectName()+"  ·  "+title);
            boolean uncertain=drafts.pending(draftKey())!=null&&!sending;
            receiptNote.setVisibility(uncertain&&known?View.VISIBLE:View.GONE);
            if(uncertain)receiptNote.setText(awaitingReceipt?"正在核对发送结果，消息不会自动重发":"未能确认送达，请先检查会话，避免重复发送");
            enable(send,online()&&known&&!sending&&!busy&&!awaitingReceipt&&(tid.isEmpty()||loaded));
        }
        else{
            enable(newChat,online()&&!projects.isEmpty());
            if(projects.isEmpty())showEmptyState();
        }
    }
    void showEmptyState(){
        info.setVisibility(View.VISIBLE);
        if(online())info.setText("在电脑端开启「在手机端显示」后，会话会出现在这里");
        else if(state==Connection.CHECKING)info.setText("正在连接 "+machine+"…");
        else info.setText("点顶部电脑名称可切换或添加电脑");
    }
    void ping(){
        ui.removeCallbacks(ping);
        if(!visible||!connectedPage()||checking)return;
        checking=true;
        Link current=link;
        String checkKey=draftKey(),checkProject=project;
        DraftBook.Pending pending=screen.equals("chat")&&!sending?drafts.pending(checkKey):null;
        heartbeat.execute(()->{
            try{
                JSONObject req=new JSONObject();
                if(pending!=null)req.put("requestId",pending.id).put("projectId",checkProject);
                JSONObject data=current.post("status",req);
                String device=data.getString("device");
                JSONArray rows=data.getJSONArray("projects");
                Map<String,JSONObject> next=new LinkedHashMap<>();
                for(int i=0;i<rows.length();i++){
                    JSONObject row=rows.getJSONObject(i);
                    next.put(row.getString("id"),row);
                }
                ui.post(()->{
                    if(current!=link)return;
                    checking=false;
                    ComputerBook updated=computers.sync(current,device);
                    if(updated!=computers){
                        boolean configChanged=!updated.active().saved.equals(computers.active().saved);
                        if(persist(updated)&&configChanged&&current.remote!=null&&!current.away)pop("远程设置已同步");
                    }
                    if(!connectedPage()||!visible)return;
                    boolean resume=!online();
                    if(state==Connection.OFFLINE)pop("电脑已重新连接");
                    state=Connection.ONLINE;machine=computers.active().title();fastSync=data.optInt("syncVersion")>=1;
                    boolean changed=!projects.keySet().equals(next.keySet());
                    projects.clear();projects.putAll(next);
                    if(!resumeFilter.isEmpty()){
                        if(projects.containsKey(resumeFilter))filter=resumeFilter;
                        resumeFilter="";
                    }
                    if(!resumeProject.isEmpty()){
                        String target=resumeProject;
                        resumeProject="";
                        if(screen.equals("list")&&projects.containsKey(target)){
                            openChat(target,resumeThread,resumeTitle);
                            return;
                        }
                    }
                    if(pending!=null&&screen.equals("chat")&&draftKey().equals(checkKey)
                            &&pending==drafts.pending(checkKey)&&projects.containsKey(checkProject)){
                        JSONObject receipt=data.optJSONObject("receipt");
                        String outcome=receipt==null?"unknown":receipt.optString("state");
                        awaitingReceipt=outcome.equals("pending");
                        if(outcome.equals("sent")&&!receipt.optString("id").isEmpty()){
                            delivered(receipt.optString("id"),true);
                        }else if(outcome.equals("rejected")){
                            drafts.rejected(checkKey);pop("电脑未接受这条消息，草稿已保留");
                        }
                    }
                    if(screen.equals("list")&&changed){
                        if(!projects.containsKey(filter))filter="";
                        drawChips();reloadList();
                    }else if(screen.equals("chat")&&!projects.containsKey(project)){
                        loaded=false;last=version="";body.removeAllViews();rendered.clear();transcript.clear();updateJump();info.setText("");
                    }else if(resume||changed)refresh();
                    paintStatus();
                    ui.removeCallbacks(ping);ui.postDelayed(ping,4000);
                });
            }catch(Exception e){
                ui.post(()->{
                    if(current!=link)return;
                    checking=false;
                    if(!connectedPage()||!visible)return;
                    int code=e instanceof Link.Rejected?((Link.Rejected)e).status:0;
                    Connection next=code==401?Connection.EXPIRED:code==404?Connection.UPDATE:Connection.OFFLINE;
                    if(state!=next&&next==Connection.OFFLINE)pop("与电脑的连接已断开");
                    if(next==Connection.EXPIRED){
                        projects.clear();threads=null;body.removeAllViews();rendered.clear();transcript.clear();loaded=false;last=version="";
                        if(screen.equals("chat"))updateJump();
                        if(screen.equals("list"))drawChips();
                    }
                    state=next;paintStatus();ui.removeCallbacks(refresh);
                    if(next==Connection.OFFLINE)ui.postDelayed(ping,4000);
                });
            }
        });
    }
    void selectFilter(String key){
        if(!key.isEmpty()&&!projects.containsKey(key)){pop("该项目已停止共享");return;}
        listY=0;listLimit=60;
        filter=key; drawChips();scroll.scrollTo(0,0);reloadList();
    }
    void chooseProject(boolean create){
        if(projects.isEmpty()){pop("请先在电脑端启用项目");return;}
        List<String> keys=new ArrayList<>(projects.keySet());
        if(!create)keys.add(0,"");
        String[] names=new String[keys.size()];
        for(int i=0;i<names.length;i++){
            JSONObject p=projects.get(keys.get(i));
            boolean hasDraft=create&&drafts.get(computers.active().draftKey(keys.get(i),""))!=null;
            names[i]=p==null?"全部":p.optString("name")+(hasDraft?"  ·  草稿":p.optBoolean("busy")?"  ·  回复中":"");
        }
        dialog().setTitle(create?"选择新对话所属项目":"切换项目")
            .setSingleChoiceItems(names,create?-1:keys.indexOf(filter),(dialog,i)->{
                dialog.dismiss();
                if(create)openChat(keys.get(i),"","新对话");else selectFilter(keys.get(i));
            }).setNegativeButton("取消",null).show();
    }
    void rememberList(){
        listQuery=search.getText().toString();listSearching=search.getVisibility()==View.VISIBLE;
        listY=scroll.getScrollY();listLimit=shownLimit;
    }
    void openChat(String key,String id,String name){
        if(!projects.containsKey(key)){pop("该项目已停止共享");return;}
        if(screen.equals("list"))rememberList();
        project=key;chat(id,name);
    }
    void list(){
        if(!projects.containsKey(filter))filter="";
        threads=null;reset("list");header(false);
        if(listSearching){
            search.setVisibility(View.VISIBLE);
            search.setText(listQuery);search.setSelection(search.length());
        }
        newChat=button("＋   新建对话",true,v->{
            if(!filter.isEmpty())openChat(filter,"","新对话");
            else if(projects.size()==1)openChat(projects.keySet().iterator().next(),"","新对话");
            else chooseProject(true);
        });
        root.addView(newChat);paintStatus();reloadList();ui.postDelayed(ping,online()?4000:0);
    }
    void reloadList(){
        generation++;polling=false;threads=null;shownLimit=listLimit;last=version="";body.removeAllViews();
        if(projects.isEmpty())showEmptyState();
        else{info.setVisibility(View.VISIBLE);info.setText("正在同步会话…");}
        refresh();
    }
    void drawThreads(){
        String term=search.getText().toString().trim().toLowerCase(Locale.ROOT);
        body.removeAllViews();
        int count=0;
        for(int i=0;i<threads.length();i++){
            JSONObject item=threads.optJSONObject(i);
            String key=item.optString("projectId");
            if(!projects.containsKey(key))continue;
            String id=item.optString("id"),name=item.optString("title","新对话"),pname=projects.get(key).optString("name");
            String summary=item.optString("preview").replace('\n',' ').trim();
            if(!(name+" "+pname+" "+summary).toLowerCase(Locale.ROOT).contains(term))continue;
            count++;
            if(count>shownLimit){
                body.addView(button("显示更多会话",false,v->{shownLimit+=60;drawThreads();}));
                break;
            }
            LinearLayout card=row(true);card.setPadding(0,dp(14),0,dp(14));
            String mark=pname.isEmpty()?"#":pname.substring(0,pname.offsetByCodePoints(0,1));
            TextView tile=label(mark,17,ACCENT,true);tile.setGravity(Gravity.CENTER);box(tile,MINT,13);
            card.addView(tile,dp(43),dp(43));card.addView(new Space(this),dp(12),1);
            LinearLayout data=row(false),head=row(true);
            head.addView(single(name,16,INK,true),flex());
            long timestamp=item.optLong("updated")*1000;
            String date=android.text.format.DateFormat.format(android.text.format.DateUtils.isToday(timestamp)?"HH:mm":"MM-dd",timestamp).toString();
            head.addView(label("  "+date,12,GRAY,false));data.addView(head);gap(data,5);
            LinearLayout meta=row(true);
            TextView pnameLabel=single(pname,13,ACCENT,false);pnameLabel.setMaxWidth(dp(110));meta.addView(pnameLabel);
            String saved=drafts.get(computers.active().draftKey(key,id));
            String detail=item.optBoolean("busy")?"正在回复…":saved!=null?"草稿  "+saved:
                    summary.isEmpty()||summary.equals(name)?"Codex 对话":summary;
            meta.addView(single("  ·  "+detail,14,GRAY,false),flex());
            data.addView(meta);card.addView(data,flex());
            card.setOnClickListener(v->openChat(key,id,name));body.addView(card);divider(body);
        }
        if(listY>0){
            int g=generation,y=listY;listY=0;
            scroll.post(()->{if(g==generation)scroll.scrollTo(0,y);});
        }
        info.setText("");info.setVisibility(View.GONE);
        if(count==0){
            gap(body,24);TextView msg=label(term.isEmpty()?"还没有会话\n点击下方按钮发起第一条对话":"没有匹配的会话",15,GRAY,false);
            msg.setGravity(Gravity.CENTER);body.addView(msg);
        }
    }
    void chat(String id,String name){
        tid=id;title=name;reset("chat");header(true);
        awaitingReceipt=drafts.pending(draftKey())!=null;
        receiptNote=label("",13,WARN,false);
        receiptNote.setPadding(0,dp(5),0,dp(6));root.addView(receiptNote);
        LinearLayout compose=row(true);draft=new EditText(this);
        draft.setHint("发消息给 Codex");draft.setTextSize(16);draft.setMaxLines(5);draft.setTextColor(INK);draft.setHintTextColor(GRAY);
        draft.setPadding(dp(13),dp(11),dp(13),dp(11));box(draft,SUB,16);((GradientDrawable)draft.getBackground()).setStroke(dp(1),LINE);
        draft.setText(drafts.get(draftKey()));draft.setSelection(draft.length());
        compose.addView(draft,new LinearLayout.LayoutParams(0,-2,1));
        compose.addView(new Space(this),dp(9),1);
        send=button("↑",true,v->send());send.setContentDescription("发送");send.setTextSize(21);
        send.setPadding(0,0,0,0);compose.addView(send,dp(48),dp(48));root.addView(compose);
        TextView hint=label("代码只读 · 可对话",12,GRAY,false);hint.setGravity(Gravity.CENTER);gap(root,5);root.addView(hint);
        info.setText(id.isEmpty()?"新会话将保存在此项目":"正在读取会话…");
        paintStatus();refresh();ping();
    }

    void copyText(String text){
        if(text.isEmpty())return;
        if(text.length()>180000){pop("内容较长，请长按选择需要的部分");return;}
        try{
            getSystemService(ClipboardManager.class).setPrimaryClip(ClipData.newPlainText("轻连",text));
            if(Build.VERSION.SDK_INT<33)pop("已复制");
        }catch(RuntimeException error){pop("无法复制，请长按选择文字");}
    }
    TextView copyButton(String title,String text){
        TextView copy=label(title,13,ACCENT,true);
        copy.setGravity(Gravity.CENTER);copy.setMinHeight(dp(40));
        copy.setPadding(dp(9),0,dp(9),0);copy.setOnClickListener(v->copyText(text));
        return copy;
    }
    View codeBlock(ReplyParts.Part part){
        LinearLayout block=row(false);box(block,SUB,12);
        ((GradientDrawable)block.getBackground()).setStroke(dp(1),LINE);
        LinearLayout header=row(true);
        header.setPadding(dp(13),0,dp(4),0);
        header.addView(single(part.language,13,GRAY,true),flex());
        TextView wrap=label("换行",13,ACCENT,true);wrap.setGravity(Gravity.CENTER);
        header.addView(wrap,dp(54),dp(40));header.addView(copyButton("复制",part.text));
        block.addView(header);divider(block);
        HorizontalScrollView pan=new HorizontalScrollView(this);
        TextView code=label(part.text,14,INK,false);code.setTypeface(Typeface.MONOSPACE);
        code.setTextIsSelectable(true);code.setLineSpacing(dp(4),1f);
        code.setPadding(dp(13),dp(12),dp(13),dp(13));
        pan.addView(code);block.addView(pan,new LinearLayout.LayoutParams(-1,-2));
        wrap.setOnClickListener(v->{
            if(code.getParent()==pan){
                pan.removeView(code);block.removeView(pan);
                block.addView(code,new LinearLayout.LayoutParams(-1,-2));wrap.setText("横滑");
            }else{
                block.removeView(code);pan.addView(code,new FrameLayout.LayoutParams(-2,-2));
                block.addView(pan,new LinearLayout.LayoutParams(-1,-2));wrap.setText("换行");
            }
        });
        return block;
    }
    View messageView(JSONObject line)throws JSONException{
        boolean me=line.getString("role").equals("me");
        String raw=line.getString("text");
        LinearLayout cell=row(false);
        if(me){
            TextView text=label(raw,16,INK,false);text.setTextIsSelectable(true);
            text.setPadding(dp(14),dp(12),dp(14),dp(12));box(text,USER,16);
            LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(-2,-2);
            lp.gravity=Gravity.END;lp.setMargins(dp(28),0,0,0);cell.addView(text,lp);
        }else{
            LinearLayout byline=row(true);byline.addView(label("Codex",14,ACCENT,true),flex());
            byline.addView(copyButton("复制全文",raw));cell.addView(byline);
            boolean first=true;
            for(ReplyParts.Part part:ReplyParts.parse(raw)){
                if(!first)gap(cell,10);
                first=false;
                if(part.code())cell.addView(codeBlock(part));
                else{
                    TextView text=label(part.text,16,INK,false);text.setTextIsSelectable(true);
                    text.setLineSpacing(dp(6),1f);cell.addView(text);
                }
            }
        }
        gap(cell,16);return cell;
    }
    void updateJump(){
        jump.setVisibility(body.getHeight()-scroll.getHeight()-scroll.getScrollY()>dp(110)?View.VISIBLE:View.GONE);
    }
    void showChat(JSONObject result)throws Exception{
        JSONArray lines=transcript.apply(result);busy=result.optBoolean("busy");
        String err=result.optString("error","");
        info.setText(!err.isEmpty()?err:busy?"Codex 正在回复…":"");
        loaded=true;paintStatus();
        boolean bottom=rendered.isEmpty()||body.getHeight()-scroll.getHeight()-scroll.getScrollY()<dp(80);
        // Keep unchanged views, including selected text and the user's code wrapping choices.
        int common=0;
        while(common<lines.length()&&common<rendered.size()
                &&rendered.get(common).equals(lines.getJSONObject(common).toString()))common++;
        if(common==lines.length()&&common==rendered.size())return;
        if(common<rendered.size()){
            body.removeViews(common,rendered.size()-common);
            rendered.subList(common,rendered.size()).clear();
        }
        for(int i=common;i<lines.length();i++){
            JSONObject line=lines.getJSONObject(i);
            body.addView(messageView(line));rendered.add(line.toString());
        }
        int g=generation;
        scroll.post(()->{
            if(g!=generation)return;
            if(bottom)scroll.scrollTo(0,body.getHeight());
            updateJump();
        });
    }
    void refresh(){
        ui.removeCallbacks(refresh);
        boolean chat=screen.equals("chat");
        if(!visible||!online()||(chat?!projects.containsKey(project):projects.isEmpty())||polling||sending||!connectedPage()||(chat&&tid.isEmpty()))return;
        int g=generation;String id=tid,key=project,known=version;Link server=link;polling=true;
        boolean fast=fastSync;String prefix=transcript.prefix;
        List<String> targets=filter.isEmpty()?new ArrayList<>(projects.keySet()):Collections.singletonList(filter);
        net.execute(()->{
            try{
                JSONObject result=server.refresh(key,chat?id:null,targets,known,prefix,fast,()->g==generation);
                ui.post(()->{
                    if(g!=generation)return;
                    polling=false;
                    if(!sending){
                        if(result.optBoolean("unchanged")){
                            if(visible&&online())ui.postDelayed(refresh,refreshDelay(chat));
                            return;
                        }
                        try{
                            if(chat){
                                if(!projects.containsKey(key))return;
                                showChat(result);
                            }else{
                                JSONArray rows=result.getJSONArray("threads");
                                if(!last.equals(rows.toString())){
                                    last=rows.toString();threads=rows;drawThreads();
                                }
                                if(result.optInt("failed")>0){
                                    info.setVisibility(View.VISIBLE);info.setText("部分项目暂未同步，稍后自动重试");
                                }else{
                                    info.setVisibility(View.GONE);
                                }
                            }
                            version=result.optString("version","");
                        }catch(Exception e){version="";info.setVisibility(View.VISIBLE);info.setText("读取会话失败");}
                        if(visible&&online())ui.postDelayed(refresh,refreshDelay(chat));
                    }
                });
            }catch(Exception e){ui.post(()->{
                if(g!=generation)return;
                polling=false;
                if(!sending){
                    info.setVisibility(View.VISIBLE);info.setText(error(e));version="";
                    if(visible){ping();ui.postDelayed(refresh,6000);}
                }
            });}
        });
    }
    int refreshDelay(boolean chat){
        if(!chat)return 6000;
        return fastSync&&busy?900:2000;
    }
    void send(){
        String content=draft.getText().toString().trim();
        if(content.isEmpty()||sending||busy||awaitingReceipt||!online()||!projects.containsKey(project))return;
        if(content.codePointCount(0,content.length())>8000){pop("单条消息最多 8000 字，请分段发送");return;}
        if(drafts.pending(draftKey())!=null){
            String key=draftKey();int g=generation;
            DraftBook.Pending pending=drafts.pending(key);
            dialog().setTitle("上次消息可能已送达").setMessage("请先核对历史记录。继续发送可能让 Codex 重复执行。")
                .setPositiveButton("仍然发送",(d,i)->{
                    if(g==generation&&pending==drafts.pending(key)&&!awaitingReceipt&&online()&&projects.containsKey(project)){
                        drafts.rejected(key);send();
                    }
                }).setNegativeButton("取消",null).show();
            return;
        }
        DraftBook.Pending attempt=drafts.begin(draftKey(),content);
        sending=true;paintStatus();draft.setEnabled(false);info.setText("正在发送…");
        String id=tid,key=project;int g=generation;Link server=link;
        net.execute(()->{
            try{
                JSONObject data=new JSONObject().put("text",content).put("projectId",key).put("requestId",attempt.id);
                if(!id.isEmpty())data.put("id",id);
                String next=server.post("send",data).getString("id");
                ui.post(()->{if(g==generation){
                    delivered(next,false);
                }});
            }catch(Exception e){ui.post(()->{if(g==generation){
                sending=false;draft.setEnabled(true);
                boolean rejected=e instanceof Link.Rejected&&((Link.Rejected)e).status<500;
                if(rejected)drafts.rejected(draftKey());
                awaitingReceipt=!rejected&&fastSync;
                String msg=rejected?error(e):"未收到回执，已保留草稿";
                info.setText(msg);pop(msg);paintStatus();ping();
                if(!tid.isEmpty())ui.postDelayed(refresh,6000);
            }});}
        });
    }
    void delivered(String next,boolean recovered){
        // Discard any read started before a delayed acknowledgement arrived.
        generation++;polling=false;
        String keep=drafts.delivered(draftKey(),computers.active().draftKey(project,next),draft.getText().toString());
        sending=false;awaitingReceipt=false;busy=true;
        draft.setText(keep);draft.setSelection(draft.length());draft.setEnabled(true);
        if(tid.isEmpty())title="新对话";
        tid=next;version="";info.setText("已发送，等待回复…");
        if(recovered)pop("已确认电脑收到消息");
        paintStatus();refresh();
    }
    void back(){
        if(sending){pop("请等待发送结果");return;}
        if(screen.equals("chat")){
            saveDraft();
            list();
        }else if(screen.equals("scan"))cancelScan();
        else if(!screen.equals("pair"))finish();
    }
    public void onBackPressed(){back();}
    protected void onResume(){
        super.onResume();visible=true;startCam();
        if(connectedPage()){
            if(online())state=Connection.CHECKING;
            paintStatus();ping();
        }
    }
    protected void onPause(){
        visible=false;ui.removeCallbacks(refresh);ui.removeCallbacks(ping);stopCam();
        if(connectedPage()&&online()){
            Link current=link;
            heartbeat.execute(()->{
                try{current.post("status",new JSONObject().put("background",true));}
                catch(Exception ignored){/* Android may suspend networking on screen lock. */}
            });
        }
        super.onPause();
    }
    protected void onDestroy(){closeSheet();generation++;link=null;net.shutdownNow();heartbeat.shutdownNow();super.onDestroy();}
}
