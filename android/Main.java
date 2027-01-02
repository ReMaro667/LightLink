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
    FrameLayout workspace;
    Sidebar sidebar;
    final ThreadIndex index=new ThreadIndex();
    final Runnable inboxTick=()->loadInbox();
    volatile int inboxEpoch;
    boolean fetching;
    String initialQuery="",initialFold="";
    void palette(){
        int night=getResources().getConfiguration().uiMode & android.content.res.Configuration.UI_MODE_NIGHT_MASK;
        dark=getPreferences(0).getBoolean("dark",night==android.content.res.Configuration.UI_MODE_NIGHT_YES);
        INK=dark?0xfff6f6f8:0xff121316;ACCENT=dark?0xff67b0ff:0xff0067da;
        GRAY=dark?0xffa2a4ab:0xff666973;BG=dark?0xff0b0b0d:Color.WHITE;
        MINT=dark?0xff17293f:0xffe6f1ff;SUB=dark?0xff222327:0xfff1f2f6;
        LINE=dark?0xff34353b:0xffe1e3ea;PRIMARY=0xff0669da;ON=Color.WHITE;USER=PRIMARY;
        GOOD=dark?0xff6adfa3:0xff087a49;WARN=dark?0xffff9c83:0xffb0351e;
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
    Executor exitNotice=job->new Thread(job,"LightLink-exit").start();
    boolean exiting;
    final Handler ui=new Handler(Looper.getMainLooper());
    final DraftBook drafts=new DraftBook();
    final Attachments attachments=new Attachments(this);
    String resumeProject="",resumeThread="",resumeTitle="",resumeFilter="";
    TextView receiptNote,accessNote,review;
    JSONObject pendingReview;
    Dialog reviewSheet;
    QuestionCard questionCard;
    LinearLayout composer;
    EditText dictationTarget;
    boolean deciding;
    TextView jump;
    final List<ChatRows.Row> rendered=new ArrayList<>();
    final Map<String,Boolean> disclosures=new HashMap<>();
    final Link.Transcript transcript=new Link.Transcript();
    boolean awaitingReceipt;
    volatile Link link;
    ComputerBook computers=ComputerBook.empty();
    final Map<String,Bundle> positions=new HashMap<>();
    Dialog sheet;
    boolean saveWarning;
    volatile int generation;
    String tid="", screen="", version="";
    boolean fastSync;
    TextView info,badge,banner,deviceName,headline;
    String stopId="";
    boolean stopping;
    View send,stop,newChat;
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
        clearReview();questionCard=null;composer=null;dictationTarget=null;deciding=false;
        stopId="";stopping=false;
        generation++; screen=name; version=""; polling=false;loaded=false;busy=false;
        rendered.clear();transcript.clear();disclosures.clear();
        ui.removeCallbacks(refresh); ui.removeCallbacks(ping);stopCam(); preview=null;
        root=row(false);root.setBackgroundColor(BG);
        root.setPadding(dp(17),dp(6),dp(17),dp(9));
        if(connectedPage()){
            root.setFocusableInTouchMode(true);
            if(workspace==null){
                workspace=new FrameLayout(this);
                sidebar=new Sidebar(this);
                workspace.addView(sidebar,-1,-1);setContentView(workspace);
            }
            if(workspace.getChildCount()>1)workspace.removeViewAt(0);
            if(sidebar.opened)root.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO_HIDE_DESCENDANTS);
            workspace.addView(root,0,new FrameLayout.LayoutParams(-1,-1));
        }else{
            sidebar=null;workspace=null;setContentView(root);
        }
    }
    TextView single(String value,int size,int color,boolean bold){
        TextView t=label(value,size,color,bold);
        t.setSingleLine(true);t.setEllipsize(TextUtils.TruncateAt.END);return t;
    }
    LinearLayout.LayoutParams flex(){return new LinearLayout.LayoutParams(0,-2,1);}
    Glyph action(String name,String desc,View.OnClickListener tap){
        Glyph view=new Glyph(this,name,INK,21,44,desc,tap);box(view,SUB,24);return view;
    }
    void header(){
        LinearLayout top=row(true);
        top.setPadding(0,dp(3),0,dp(9));
        top.addView(action("drawer","打开会话侧栏",v->sidebar.show(Sidebar.Fold.NONE)),dp(44),dp(44));
        LinearLayout titleArea=row(false);titleArea.setGravity(Gravity.CENTER);
        LinearLayout line=row(true);line.setGravity(Gravity.CENTER);
        deviceName=single("",17,INK,true);deviceName.setGravity(Gravity.CENTER);
        line.addView(deviceName,new LinearLayout.LayoutParams(-2,-2,1));
        line.addView(new Glyph(this,"chevron",GRAY,14,18,null,null),dp(18),dp(18));
        titleArea.addView(line,-2,-2);
        badge=single("",12,GRAY,false);badge.setGravity(Gravity.CENTER);
        titleArea.addView(badge,-1,-2);titleArea.setMinimumHeight(dp(48));
        titleArea.setOnClickListener(v->sidebar.show(projects.isEmpty()?Sidebar.Fold.COMPUTERS:Sidebar.Fold.PROJECTS));
        top.addView(titleArea,flex());
        newChat=action("compose","新建对话",v->sidebar.create());
        top.addView(newChat,dp(44),dp(44));root.addView(top);divider(root);
        banner=label("",14,WARN,true);box(banner,ALERT,12);
        banner.setPadding(dp(13),dp(10),dp(13),dp(10));
        banner.setOnClickListener(v->sidebar.show(online()?Sidebar.Fold.NONE:Sidebar.Fold.COMPUTERS));root.addView(banner);
        review=button("",false,v->showReview());
        review.setVisibility(View.GONE);root.addView(review);
        headline=single(title,13,GRAY,false);headline.setGravity(Gravity.CENTER);
        headline.setPadding(0,dp(13),0,dp(10));root.addView(headline);
        info=label("",13,GRAY,false);info.setGravity(Gravity.CENTER);root.addView(info);
        scroll=new ScrollView(this);body=row(false);scroll.addView(body);
        FrameLayout viewport=new FrameLayout(this);
        viewport.addView(scroll,new FrameLayout.LayoutParams(-1,-1));
        jump=button("↓  最新消息",false,v->scroll.smoothScrollTo(0,body.getHeight()));
        jump.setTextSize(13);jump.setVisibility(View.GONE);jump.setElevation(dp(3));
        FrameLayout.LayoutParams lp=new FrameLayout.LayoutParams(-2,-2,Gravity.BOTTOM|Gravity.END);
        lp.setMargins(0,0,dp(4),dp(6));viewport.addView(jump,lp);
        root.addView(viewport,new LinearLayout.LayoutParams(-1,0,1));
        scroll.setOnScrollChangeListener((v,x,y,oldX,oldY)->{if(v==scroll)updateJump();});
        gap(root,9);
    }
    void toggleTheme(){
        if(sending){pop("正在发送，请稍候");return;}
        getPreferences(0).edit().putBoolean("dark",!dark).apply();
        recreate();
    }
    void focusDraft(){
        EditText input=draft;
        if(input!=null)input.postDelayed(()->{
            if(input!=draft||questionCard!=null||!visible||sidebar==null||sidebar.opened)return;
            input.requestFocus();
            getSystemService(android.view.inputmethod.InputMethodManager.class).showSoftInput(input,0);
        },235);
    }
    void divider(LinearLayout parent){
        View line=new View(this);line.setBackgroundColor(LINE);parent.addView(line,-1,dp(1));
    }
    public void onCreate(Bundle b){
        super.onCreate(b);palette();
        if(Build.VERSION.SDK_INT>=33){
            getOnBackInvokedDispatcher().registerOnBackInvokedCallback(
                android.window.OnBackInvokedDispatcher.PRIORITY_DEFAULT,this::back);
        }
        loadComputers(b);
    }
    void loadComputers(Bundle b){
        try{
            String value=PairVault.load(getPreferences(0));
            computers=ComputerBook.load(value,getPreferences(0).getString("pair",""));
            if(value.startsWith("LC1|")||getPreferences(0).contains("link"))persist(computers);
            if(b!=null&&computers.active()!=null&&computers.selected.equals(b.getString("pair",""))){
                attachments.restore(b);
                try{drafts.restore(b.getString("drafts","[]"));}catch(JSONException invalid){drafts.clear();}
                initialFold=b.getString("sidebar","");
                initialQuery=b.getString("search","");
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
        if(sidebar!=null&&sidebar.opened){
            state.putString("sidebar",sidebar.fold.name());
            state.putString("search",sidebar.search.getText().toString());
        }
        state.putString("pair",computers.selected);
        attachments.save(state);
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
        projects.clear();invalidateIndex();project=tid=title=filter="";
        if(sidebar!=null)sidebar.clear();
        checking=fastSync=sending=awaitingReceipt=false;
        attachments.supported=false;
        attachments.restored=null;attachments.pickerKey="";attachments.saving=null;
        state=Connection.CHECKING;
        resumeProject=resumeThread=resumeTitle=resumeFilter="";
        draft=null;scroll=null;body=null;
        send=stop=newChat=null;receiptNote=jump=badge=banner=deviceName=headline=info=null;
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
        home();
        if(!initialFold.isEmpty()){
            sidebar.show(Sidebar.Fold.valueOf(initialFold));sidebar.search.setText(initialQuery);
            initialFold=initialQuery="";
        }
    }
    void change(ComputerBook next){
        ComputerBook old=computers;
        boolean switchPC=!next.selected.equals(old.selected);
        if(switchPC)rememberPosition();
        saveWarning=false;
        if(!persist(next)){
            if(screen.equals("pair")){
                pop("配对未保存，请检查手机存储。新配对需在电脑解除后重试");cancelScan();
            }
            return;
        }
        for(String id:old.entries.keySet())if(!next.entries.containsKey(id)){
            drafts.forget(id);positions.remove(id);
        }
        if(switchPC||screen.equals("pair")){
            detach();
            try{activate();}catch(Exception failure){loadComputers(null);}
        }else{
            machine=computers.active().title();paintStatus();sidebar.refresh(true);
        }
    }
    void requestScan(){
        if(checkSelfPermission(Manifest.permission.CAMERA)!=PackageManager.PERMISSION_GRANTED)
            requestPermissions(new String[]{Manifest.permission.CAMERA},1);
        else scan();
    }
    void pairByKey(){
        if(sending||deciding){pop("正在发送，请稍候");return;}
        LinearLayout box=sheet("输入配对密钥");
        box.addView(label("在电脑「远程连接」中点「生成配对密钥」，将完整密钥粘贴到这里。手机可以直接使用移动网络。",15,GRAY,false));
        gap(box,14);
        EditText input=new EditText(this);
        input.setHint("LLP1 或 LLP2 开头的配对密钥");
        input.setSingleLine(true);input.setTextSize(15);input.setTextColor(INK);input.setHintTextColor(GRAY);
        input.setInputType(InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_VARIATION_PASSWORD);
        input.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO);
        input.setImeOptions(android.view.inputmethod.EditorInfo.IME_FLAG_NO_PERSONALIZED_LEARNING);
        input.setSaveEnabled(false);
        input.setFilters(new InputFilter[]{new InputFilter.LengthFilter(768)});
        LinearLayout field=row(true);
        field.addView(input,new LinearLayout.LayoutParams(0,dp(54),1));
        field.addView(button("粘贴",false,v->{
            ClipboardManager clipboard=getSystemService(ClipboardManager.class);
            ClipData clip=clipboard.getPrimaryClip();
            CharSequence text=clip==null||clip.getItemCount()==0?null:clip.getItemAt(0).getText();
            if(text==null){pop("剪贴板中没有配对密钥");return;}
            input.setText(text);input.setSelection(input.length());
        }));
        box.addView(field);gap(box,8);
        TextView hint=label("请勿输入中转主机密钥或换机码。",13,GRAY,false);
        box.addView(hint);gap(box,16);
        box.addView(button("连接电脑",true,v->{
            Remote.PairKey invite;
            try{invite=new Remote.PairKey(input.getText().toString(),computers);}
            catch(Exception e){
                hint.setTextColor(WARN);
                hint.setText(e instanceof java.io.IOException&&e.getMessage()!=null?e.getMessage():"密钥格式无效，请复制完整密钥");
                return;
            }
            ComputerBook book=computers;
            input.setText("");closeSheet();rememberPosition();detach();
            reset("pair");root.setGravity(Gravity.CENTER);
            root.addView(label("正在通过中转验证电脑…",18,ACCENT,true));
            int g=generation;
            net.execute(()->{
                try{
                    ComputerBook next=invite.connect(book);
                    ui.post(()->{if(g==generation)change(next);});
                }catch(Exception e){
                    ui.post(()->{if(g==generation){
                        pop(e instanceof Link.Rejected?e.getMessage():"连接失败，请检查网络、两端时间和密钥有效期，确认电脑中转已就绪");
                        cancelScan();
                    }});
                }
            });
        }));
        gap(box,10);
        box.addView(button("局域网扫码连接",false,v->{closeSheet();requestScan();}));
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
        root.addView(label("在手机上继续电脑里的编程对话",18,GRAY,false));gap(root,36);
        root.addView(label("电脑端添加项目后，在「远程连接」生成配对密钥。手机无需和电脑连接同一网络。",16,INK,false));gap(root,28);
        root.addView(button("输入配对密钥",true,v->pairByKey()));gap(root,10);
        root.addView(button("局域网扫码连接",false,v->requestScan()));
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
    String assistantName(String key){
        JSONObject p=projects.get(key);
        return p!=null&&"opencode".equals(p.optString("engine"))?"OpenCode":"Codex";
    }
    String projectName(){
        JSONObject p=projects.get(project);
        return p==null?"未共享项目":p.optString("name");
    }
    String draftKey(){return computers.active().draftKey(project,tid);}
    void enable(View button, boolean ready){
        button.setEnabled(ready);button.setAlpha(ready?1f:.45f);
    }
    void closeSheet(){
        if(sheet!=null){sheet.dismiss();sheet=null;}
    }
    LinearLayout sheet(String title){
        closeSheet();
        Dialog panel=new Dialog(this);
        sheet=panel;
        panel.requestWindowFeature(Window.FEATURE_NO_TITLE);
        panel.setCanceledOnTouchOutside(true);
        panel.setOnDismissListener(d->{if(sheet==panel){sheet=null;}});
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
    String connectionText(){
        switch(state){
        case ONLINE:return link.away?"远程":"局域网";
        case EXPIRED:return "配对失效";
        case UPDATE:return "版本不兼容";
        case OFFLINE:return "已断开";
        default:return "连接中";
        }
    }
    CharSequence statusLabel(String suffix){
        SpannableString text=new SpannableString("●  "+suffix);
        text.setSpan(new android.text.style.ForegroundColorSpan(statusColor()),0,1,Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
        return text;
    }
    int statusColor(){return online()?GOOD:state==Connection.CHECKING?GRAY:WARN;}
    String connectionDetails(){
        if(online()){
            Remote active=link.remote;
            String kind=active!=null&&active.direct()?"自建中转":"远程中转";
            String route=link.away?kind:active==null?"局域网":"局域网 · 已配置"+kind;
            return route+" · "+link.latency+" ms";
        }
        if(state==Connection.OFFLINE)return "电脑连接已断开，正在自动重连";
        if(state==Connection.EXPIRED)return "配对失效，请在电脑上解除配对后重新连接";
        if(state==Connection.UPDATE)return "请更新电脑端后重新连接";
        return "正在连接 "+machine+"…";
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
            change(computers.rename(id,alias.getText().toString()));closeSheet();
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
        buttons.addView(button("取消",false,v->closeSheet()),flex());
        buttons.addView(new Space(this),dp(10),1);
        TextView forget=button("确认忘记",false,v->{closeSheet();change(computers.remove(id));});
        forget.setTextColor(WARN);box(forget,ALERT,13);buttons.addView(forget,flex());
        content.addView(buttons);
    }
    boolean writable(){
        JSONObject current=projects.get(project);
        return current!=null&&current.optBoolean("writable");
    }
    boolean followsCodex(){
        JSONObject current=projects.get(project);
        return current!=null&&current.optBoolean("followsCodex");
    }
    boolean canUpload(){
        JSONObject current=projects.get(project);
        return current!=null&&current.optBoolean("uploads",writable());
    }
    boolean canReview(){
        return followsCodex()||writable();
    }
    void clearReview(){
        if(pendingReview!=null)version="";
        pendingReview=null;
        if(reviewSheet!=null){
            if(sheet==reviewSheet)closeSheet();
            reviewSheet=null;
        }
    }
    String waitingProject(){
        for(Map.Entry<String,JSONObject> entry:projects.entrySet()){
            JSONObject p=entry.getValue();
            if(!p.isNull("approvalThread")&&!p.optString("approvalThread").isEmpty()&&
                    !(screen.equals("chat")&&entry.getKey().equals(project)&&p.optString("approvalThread").equals(tid)))
                return entry.getKey();
        }
        return "";
    }
    void paintReview(){
        if(!online()||!canReview())clearReview();
        if(questionCard!=null){
            if(!projects.containsKey(project))updateQuestion(null);
            else questionCard.paint();
        }
        String other=waitingProject();
        boolean here=pendingReview!=null;
        review.setVisibility(online()&&(here||!other.isEmpty())?View.VISIBLE:View.GONE);
        enable(review,!deciding&&!sending&&!stopping);
        if(here)review.setText(deciding?"正在提交审批…":"待审批 · "+pendingReview.optString("kind")+"    查看");
        else if(!other.isEmpty())review.setText("待审批 · "+projects.get(other).optString("name")+"    前往");
    }
    void showReview(){
        if(!online()||deciding||sending)return;
        if(pendingReview==null){
            String key=waitingProject();
            if(!key.isEmpty()){
                String id=projects.get(key).optString("approvalThread");
                String name="待审批会话";
                for(JSONObject item:index.rows)if(key.equals(item.optString("projectId"))&&id.equals(item.optString("id")))
                    name=item.optString("title",name);
                saveDraft();openChat(key,id,name);
            }
            return;
        }
        JSONObject request=pendingReview;
        LinearLayout content=sheet("审批"+request.optString("kind"));reviewSheet=sheet;
        content.addView(label(machine+" · "+projectName()+" · "+assistantName(project),14,GRAY,true));
        gap(content,10);
        content.addView(label("仅对本次操作生效。请求发出 2 分钟后自动拒绝。",14,GRAY,false));
        if("执行命令".equals(request.optString("kind"))){
            gap(content,6);
            content.addView(label("命令可能访问网络或修改项目外的文件，请核对完整命令。",14,WARN,true));
        }
        String cwd=request.optString("cwd");
        if(!cwd.isEmpty()){gap(content,10);content.addView(label("工作目录\n"+cwd,13,GRAY,false));}
        String reason=request.optString("reason");
        if(!reason.isEmpty()){gap(content,10);content.addView(label("工具说明\n"+reason,14,INK,false));}
        gap(content,12);
        TextView details=label(request.optString("detail"),14,INK,false);
        details.setTypeface(Typeface.MONOSPACE);details.setTextIsSelectable(true);
        details.setTextDirection(View.TEXT_DIRECTION_LTR);
        details.setPadding(dp(12),dp(12),dp(12),dp(12));box(details,SUB,10);
        content.addView(details);gap(content,16);
        LinearLayout buttons=row(true);
        buttons.addView(button("拒绝",false,v->decide(request,false)),flex());
        buttons.addView(new Space(this),dp(10),1);
        TextView once=button("仅允许这次",true,v->decide(request,true));
        once.setFilterTouchesWhenObscured(true);
        buttons.addView(once,flex());content.addView(buttons);
    }
    void hideInput(){
        getSystemService(android.view.inputmethod.InputMethodManager.class).hideSoftInputFromWindow(root.getWindowToken(),0);
    }
    void dictate(QuestionCard card){
        if(card!=questionCard||card.custom==null||deciding)return;
        android.content.Intent intent=new android.content.Intent(android.speech.RecognizerIntent.ACTION_RECOGNIZE_SPEECH);
        intent.putExtra(android.speech.RecognizerIntent.EXTRA_LANGUAGE_MODEL,android.speech.RecognizerIntent.LANGUAGE_MODEL_FREE_FORM);
        dictationTarget=card.custom;
        try{startActivityForResult(intent,42);}
        catch(android.content.ActivityNotFoundException e){dictationTarget=null;pop("未找到语音输入服务，请使用键盘");}
    }
    protected void onActivityResult(int code,int result,android.content.Intent data){
        super.onActivityResult(code,result,data);
        attachments.result(code,result,data);
        if(code!=42)return;
        EditText target=dictationTarget;dictationTarget=null;
        if(target==null||questionCard==null||target!=questionCard.custom||result!=RESULT_OK||data==null)return;
        ArrayList<String> words=data.getStringArrayListExtra(android.speech.RecognizerIntent.EXTRA_RESULTS);
        if(words!=null&&!words.isEmpty())target.setText(words.get(0));
    }
    void updateQuestion(JSONObject request){
        if(composer==null)return;
        if(request!=null){
            JSONArray qs=request.optJSONArray("questions");
            if(qs==null||qs.length()==0||qs.length()>10||request.optString("id").isEmpty()
                    ||!tid.equals(request.optString("threadId")))request=null;
            else for(int i=0;i<qs.length();i++){
                JSONObject q=qs.optJSONObject(i);
                if(q==null||q.optString("title").isEmpty()||q.optJSONArray("options")==null){request=null;break;}
            }
        }
        if(questionCard!=null){
            if(request!=null&&request.optString("id").equals(questionCard.request.optString("id")))return;
            root.removeView(questionCard);questionCard=null;dictationTarget=null;
            composer.setVisibility(View.VISIBLE);
        }
        if(request!=null){
            hideInput();draft.clearFocus();composer.setVisibility(View.GONE);
            questionCard=new QuestionCard(this,request);
            root.addView(questionCard,root.indexOfChild(composer),new LinearLayout.LayoutParams(-1,-2));
        }
    }
    void decide(JSONObject request,boolean allow){
        if(request==pendingReview&&request!=null)submitReview(request,allow?"once":"reject",null);
    }
    void submitReview(JSONObject request,String decision,JSONArray answers){
        boolean question=answers!=null;
        if(deciding||sending||stopping||!online()||!projects.containsKey(project)||!tid.equals(request.optString("threadId")))return;
        if(question?(questionCard==null||questionCard.request!=request):(request!=pendingReview||!canReview()))return;
        if(question)info.setText("正在发送回答…");
        deciding=true;closeSheet();paintStatus();
        Link server=link;String key=project,id=tid;int g=generation;
        net.execute(()->{
            String failure="";
            try{
                JSONObject data=new JSONObject().put("projectId",key).put("id",id);
                if(question)server.post("answer",data.put("questionId",request.getString("id")).put("answers",answers));
                else server.post("approval",data.put("approvalId",request.getString("id")).put("decision",decision));
            }catch(Link.Rejected e){failure=e.getMessage();}
            catch(Exception e){failure="未能确认提交结果，请核对会话。不会自动重发。";}
            String problem=failure;
            ui.post(()->{
                if(g!=generation||server!=link)return;
                deciding=false;
                if(request==pendingReview)clearReview();
                if(!problem.isEmpty())pop(problem);
                else if(question&&questionCard!=null&&questionCard.request==request){
                    updateQuestion(null);info.setText("回答已发送");
                }
                version="";paintStatus();refresh();ping();
            });
        });
    }
    void paintStatus(){
        if(!connectedPage())return;
        boolean chat=screen.equals("chat"),known=projects.containsKey(project);
        paintReview();
        deviceName.setText(chat&&known?projectName():"轻连");
        badge.setText(statusLabel(machine+" · "+connectionText()));
        badge.setTextColor(online()?GRAY:statusColor());
        String alert=online()?chat&&!known?"项目已停止共享，请从侧栏切换会话":""
                :state==Connection.CHECKING?"":connectionDetails()+"，点此切换电脑";
        banner.setText(alert);banner.setVisibility(alert.isEmpty()?View.GONE:View.VISIBLE);
        headline.setVisibility(chat&&known&&questionCard==null?View.VISIBLE:View.GONE);
        info.setVisibility(questionCard!=null&&info.length()==0?View.GONE:View.VISIBLE);
        enable(newChat,online()&&!projects.isEmpty());
        sidebar.refresh(false);
        if(chat){
            headline.setText(title);
            accessNote.setText(followsCodex()?"跟随电脑端 Codex 配置":writable()?"项目读写 · 手机审批":"代码只读");
            accessNote.setTextColor(canReview()?ACCENT:GRAY);
            boolean uncertain=drafts.pending(draftKey())!=null&&!sending;
            receiptNote.setVisibility(uncertain&&known?View.VISIBLE:View.GONE);
            if(uncertain)receiptNote.setText(awaitingReceipt?"正在核对发送结果，消息不会自动重发":"未能确认送达，请先检查会话，避免重复发送");
            send.setVisibility(busy?View.GONE:View.VISIBLE);
            paintStop(stop);
            enable(send,online()&&known&&questionCard==null&&!deciding&&!sending&&!attachments.reading&&!busy&&!awaitingReceipt&&(tid.isEmpty()||loaded));
        }else{
            body.removeAllViews();gap(body,45);
            String text=!online()?connectionDetails():projects.isEmpty()?"请在电脑上启用共享项目":
                    !index.problem.isEmpty()?index.problem:index.loaded?"选择项目开始第一条对话":"正在同步会话…";
            TextView note=label(text,16,GRAY,false);note.setGravity(Gravity.CENTER);body.addView(note);gap(body,20);
            if(online()&&!projects.isEmpty()){
                body.addView(button("新建对话",true,v->sidebar.create()));
                if(!index.problem.isEmpty())body.addView(button("重试",false,v->loadInbox()));
            }else body.addView(button("我的电脑",false,v->sidebar.show(Sidebar.Fold.COMPUTERS)));
        }
    }
    void ping(){
        ui.removeCallbacks(ping);
        if(!visible||!connectedPage()||checking)return;
        checking=true;
        Link current=link;
        String checkKey=draftKey(),checkProject=project;
        long seq=Link.nextPresence();
        DraftBook.Pending pending=screen.equals("chat")&&!sending?drafts.pending(checkKey):null;
        heartbeat.execute(()->{
            try{
                JSONObject req=new JSONObject().put("presenceSeq",seq);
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
                    boolean restore=!resumeFilter.isEmpty();
                    if(state==Connection.OFFLINE)pop("电脑已重新连接");
                    state=Connection.ONLINE;machine=computers.active().title();fastSync=data.optInt("syncVersion")>=1;
                    attachments.supported=data.optInt("fileVersion")>=1;
                    boolean changed=!projects.keySet().equals(next.keySet());
                    projects.clear();projects.putAll(next);
                    if(changed){
                        invalidateIndex();
                        if(!projects.containsKey(filter))filter="";
                    }
                    if(!resumeFilter.isEmpty()){
                        if(projects.containsKey(resumeFilter))filter=resumeFilter;
                        resumeFilter="";
                    }
                    if(!resumeProject.isEmpty()){
                        String target=resumeProject;
                        resumeProject="";
                        if(screen.equals("list")&&projects.containsKey(target)){
                            openChat(target,resumeThread,resumeTitle);
                            sidebar.refresh(true);
                            if(sidebar.opened)loadInbox();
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
                    if(screen.equals("chat")&&!projects.containsKey(project)){
                        loaded=false;version="";body.removeAllViews();rendered.clear();transcript.clear();disclosures.clear();updateJump();info.setText("");
                    }else if(resume||changed)refresh();
                    paintStatus();
                    if(resume||changed||restore){
                        sidebar.refresh(true);
                        loadInbox();
                    }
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
                        projects.clear();invalidateIndex();body.removeAllViews();rendered.clear();transcript.clear();disclosures.clear();loaded=false;version="";
                        if(screen.equals("chat"))updateJump();
                        filter="";
                    }
                    state=next;paintStatus();sidebar.refresh(true);ui.removeCallbacks(refresh);
                    if(next==Connection.OFFLINE)ui.postDelayed(ping,4000);
                });
            }
        });
    }
    void home(){
        reset("list");header();paintStatus();ui.post(ping);
    }
    void invalidateIndex(){
        inboxEpoch++;fetching=false;index.clear();ui.removeCallbacks(inboxTick);
    }
    void loadInbox(){
        ui.removeCallbacks(inboxTick);
        if(!visible||!online()||projects.isEmpty()||fetching||sidebar==null||
                !(sidebar.opened||screen.equals("list")))return;
        fetching=true;
        final Link current=link;
        final int epoch=inboxEpoch;
        final ArrayList<String> keys=new ArrayList<>(projects.keySet());
        final String known=index.version;
        final boolean fast=fastSync;
        net.execute(()->{
            try{
                JSONObject reply=current.refresh("",null,keys,known,"",fast,()->current==link&&epoch==inboxEpoch);
                ui.post(()->finishInbox(current,epoch,reply));
            }catch(Exception e){ui.post(()->finishInbox(current,epoch,null));}
        });
    }
    void finishInbox(Link current,int epoch,JSONObject reply){
        if(current!=link||epoch!=inboxEpoch||sidebar==null)return;
        fetching=false;
        if(!visible||!online())return;
        boolean hadError=!index.problem.isEmpty();
        if(reply==null)index.problem="读取会话失败，正在重试";
        else if(!reply.optBoolean("unchanged")){
            try{index.update(reply,projects.keySet());}
            catch(JSONException e){index.version="";index.problem="读取会话失败，正在重试";}
        }else if(index.loaded)index.problem="";
        if(screen.equals("list")){
            JSONObject target=index.resume(computers.active());
            if(target!=null){
                openChat(target.optString("projectId"),target.optString("id"),target.optString("title","新对话"));
            }else paintStatus();
        }
        if(hadError||reply==null||!reply.optBoolean("unchanged"))sidebar.refresh(true);
        if(sidebar.opened||screen.equals("list"))ui.postDelayed(inboxTick,6000);
    }
    void rememberThread(){
        ComputerBook next=computers.remember(project,tid);
        if(next!=computers)persist(next);
    }
    void openChat(String key,String id,String name){
        if(!projects.containsKey(key)){pop("该项目已停止共享");return;}
        project=key;tid=id;title=name;
        reset("chat");header();
        awaitingReceipt=drafts.pending(draftKey())!=null;
        receiptNote=label("",13,WARN,false);
        receiptNote.setPadding(0,dp(5),0,dp(6));root.addView(receiptNote);
        composer=row(false);attachments.create(composer);
        LinearLayout compose=row(true);
        compose.addView(action("plus","添加附件或浏览项目文件",v->attachments.menu()),dp(44),dp(44));
        compose.addView(new Space(this),dp(8),1);
        LinearLayout field=row(true);box(field,dark?0xff1d1d20:BG,24);
        ((GradientDrawable)field.getBackground()).setStroke(Math.max(1,dp(1)),LINE);
        field.setPadding(dp(13),dp(3),dp(5),dp(3));
        draft=new EditText(this);draft.setBackground(null);draft.setTextColor(INK);
        draft.setHint("给 "+assistantName(project)+" 发消息");draft.setHintTextColor(GRAY);draft.setTextSize(16);draft.setMaxLines(5);
        draft.setMinHeight(dp(42));draft.setPadding(0,dp(6),dp(4),dp(6));
        draft.setText(drafts.get(draftKey()));draft.setSelection(draft.length());
        field.addView(draft,flex());
        FrameLayout actionSlot=new FrameLayout(this);
        send=new Glyph(this,"send",ON,19,36,"发送",v->send());box(send,PRIMARY,19);
        stop=stopButton();
        actionSlot.addView(send,-1,-1);actionSlot.addView(stop,-1,-1);
        field.addView(actionSlot,dp(36),dp(36));
        compose.addView(field,flex());composer.addView(compose);root.addView(composer);
        accessNote=label("",12,GRAY,false);accessNote.setGravity(Gravity.CENTER);gap(root,5);root.addView(accessNote);
        if(id.isEmpty()){
            TextView intro=label("在"+projectName()+"中开始",19,INK,true);intro.setGravity(Gravity.CENTER);
            gap(body,75);body.addView(intro);gap(body,9);
            TextView note=label("本次对话保存在"+machine,14,GRAY,false);note.setGravity(Gravity.CENTER);body.addView(note);
        }else info.setText("正在读取会话…");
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
    private static final java.util.regex.Pattern CODE_TOKENS=java.util.regex.Pattern.compile(
            "\"[^\"\\r\\n]*\"|'[^'\\r\\n]*'|\\b(?:true|false|null|return|class|const|let|def|import|if|else|new|public|final|void)\\b");
    CharSequence highlighted(String raw){
        if(raw.length()>16000)return raw;
        SpannableString code=new SpannableString(raw);
        java.util.regex.Matcher parts=CODE_TOKENS.matcher(raw);
        for(int i=0;i<400&&parts.find();i++){
            char c=raw.charAt(parts.start());
            int color=c=='"'||c=='\''?(dark?0xff87dfcf:0xff087856):(dark?0xffd9a6fc:0xff9539a9);
            code.setSpan(new android.text.style.ForegroundColorSpan(color),parts.start(),parts.end(),Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
        }
        return code;
    }
    // Defer creating hidden text views until the reader opens a section.
    View disclosure(String title,String key,boolean initial,View content,Runnable populate){
        LinearLayout toggle=row(true);
        Glyph arrow=new Glyph(this,"chevron",GRAY,16,24,null,null);
        toggle.addView(arrow,dp(24),dp(40));
        toggle.addView(single(title,14,GRAY,true),flex());
        toggle.setFocusable(true);
        Runnable paint=()->{
            boolean open=disclosures.getOrDefault(key,initial);
            arrow.setRotation(open?0:-90);
            toggle.setContentDescription((open?"收起":"展开")+title);
            if(open&&populate!=null)populate.run();
            content.setVisibility(open?View.VISIBLE:View.GONE);
        };
        paint.run();
        toggle.setOnClickListener(v->{
            disclosures.put(key,content.getVisibility()!=View.VISIBLE);
            paint.run();
            if(scroll!=null)scroll.post(this::updateJump);
        });
        return toggle;
    }
    View codeBlock(ReplyParts.Part part,String key){
        LinearLayout block=row(false);box(block,SUB,12);
        ((GradientDrawable)block.getBackground()).setStroke(dp(1),LINE);
        LinearLayout header=row(true),content=row(false);
        header.setPadding(dp(4),0,dp(4),0);
        int lines=1;
        for(int i=0;i<part.text.length();i++)if(part.text.charAt(i)=='\n')lines++;
        String title=part.language+(lines>1?" · "+lines+" 行":"");
        View fold=disclosure(title,key,lines<=18&&part.text.length()<=1400,content,null);
        header.addView(fold,flex());
        TextView wrap=label("换行",13,ACCENT,true);wrap.setGravity(Gravity.CENTER);
        header.addView(wrap,dp(54),dp(40));header.addView(copyButton("复制",part.text));
        block.addView(header);block.addView(content);divider(content);
        HorizontalScrollView pan=new HorizontalScrollView(this);
        TextView code=label("",14,INK,false);code.setTypeface(Typeface.MONOSPACE);code.setText(highlighted(part.text));
        code.setTextIsSelectable(true);code.setLineSpacing(dp(4),1f);
        code.setPadding(dp(13),dp(12),dp(13),dp(13));
        pan.addView(code);content.addView(pan,new LinearLayout.LayoutParams(-1,-2));
        String wrapKey=key+"/wrap";
        Runnable change=()->{
            if(code.getParent()==pan){
                pan.removeView(code);content.removeView(pan);
                content.addView(code,new LinearLayout.LayoutParams(-1,-2));wrap.setText("横滑");
            }else{
                content.removeView(code);pan.addView(code,new FrameLayout.LayoutParams(-2,-2));
                content.addView(pan,new LinearLayout.LayoutParams(-1,-2));wrap.setText("换行");
            }
        };
        if(disclosures.getOrDefault(wrapKey,false))change.run();
        wrap.setOnClickListener(v->{
            change.run();
            disclosures.put(wrapKey,code.getParent()!=pan);
            if(content.getVisibility()!=View.VISIBLE)fold.performClick();
        });
        return block;
    }
    void renderSection(LinearLayout cell,List<ReplyParts.Part> parts,String prefix){
        int index=0;
        for(ReplyParts.Part part:parts){
            if(index>0)gap(cell,10);
            String key=prefix+"/"+index++;
            if(part.code())cell.addView(codeBlock(part,key+"/code"));
            else if(part.children!=null){
                LinearLayout details=row(false);
                details.setPadding(dp(12),0,dp(4),dp(6));
                cell.addView(disclosure(part.text,key+"/details",part.open,details,()->{
                    if(details.getChildCount()==0)renderSection(details,part.children,key);
                }));
                cell.addView(details);
            }else new Markdown(this,cell).render(part.text);
        }
    }
    void renderParts(LinearLayout cell,ChatRows.Row row,int from,int to){
        for(int i=from;i<to;i++){
            if(i>from)gap(cell,10);
            renderSection(cell,ReplyParts.parse(row.parts.get(i)),row.key+"/"+i);
        }
    }
    View messageView(ChatRows.Row line){
        LinearLayout cell=row(false);
        if(line.me){
            TextView text=label(line.parts.get(0),16,ON,false);text.setTextIsSelectable(true);text.setLineSpacing(dp(5),1f);
            text.setPadding(dp(14),dp(12),dp(14),dp(12));box(text,USER,21);
            float r=dp(21),tail=dp(6);
            ((GradientDrawable)text.getBackground()).setCornerRadii(new float[]{r,r,r,r,tail,tail,r,r});
            LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(-2,-2);
            lp.gravity=Gravity.END;lp.setMargins(dp(28),0,0,0);cell.addView(text,lp);
        }else{
            if(line.header){
                LinearLayout byline=row(true);
                String assistant=assistantName(project);
                if(assistant.equals("OpenCode")){
                    byline.addView(new Glyph(this,"terminal",INK,22,30,null,null),dp(30),dp(30));
                }else{
                    ImageView mark=new ImageView(this);
                    int icon=getResources().getIdentifier("blossom","drawable",getPackageName());
                    if(icon!=0)mark.setImageResource(icon);
                    mark.setImageTintList(android.content.res.ColorStateList.valueOf(dark?Color.WHITE:Color.BLACK));
                    mark.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
                    byline.addView(mark,dp(30),dp(30));
                }
                byline.addView(new Space(this),dp(6),1);
                byline.addView(label(assistant,15,INK,true),flex());
                if(!line.answer.isEmpty())byline.addView(copyButton("复制全文",TextUtils.join("\n\n",line.answer)));
                cell.addView(byline);
                if(!line.activity.isEmpty()){
                    TextView summary=label(line.activity,13,GRAY,false);
                    summary.setPadding(0,dp(4),0,dp(8));
                    cell.addView(summary);
                }
            }
            if(line.progress>0){
                LinearLayout details=row(false);
                details.setPadding(dp(12),dp(4),dp(6),dp(14));
                cell.addView(disclosure("任务过程 · "+line.progress+" 条",line.key,false,details,()->{
                    if(details.getChildCount()==0)renderParts(details,line,0,line.progress);
                }));
                cell.addView(details);gap(cell,4);
            }
            renderParts(cell,line,line.progress,line.parts.size());
        }
        for(String raw:line.attachments){
            try{attachments.card(cell,new JSONObject(raw));}catch(JSONException ignored){}
        }
        gap(cell,16);return cell;
    }
    void updateJump(){
        jump.setVisibility(body.getHeight()-scroll.getHeight()-scroll.getScrollY()>dp(110)?View.VISIBLE:View.GONE);
    }
    void showChat(JSONObject result)throws Exception{
        List<ChatRows.Row> lines=ChatRows.group(transcript.apply(result));busy=result.optBoolean("busy");
        String active=busy?result.optString("stopId",""):"";
        stopping=!active.isEmpty()&&(result.optBoolean("stopping")||stopping&&active.equals(stopId));
        stopId=active;
        JSONObject approval=result.optJSONObject("approval");
        updateQuestion(result.optJSONObject("question"));
        if(approval==null||!tid.equals(approval.optString("threadId"))||approval.optString("id").isEmpty()){
            clearReview();
        }else if(pendingReview==null||!approval.optString("id").equals(pendingReview.optString("id"))){
            clearReview();pendingReview=approval;
        }
        String err=result.optString("error","");
        info.setText(stopping?"正在停止…":!err.isEmpty()?err:pendingReview!=null?"等待你的决定":questionCard!=null?(deciding?"正在发送回答…":""):busy?assistantName(project)+" 正在回复…":"");
        if(!loaded&&err.isEmpty())rememberThread();
        loaded=true;paintStatus();
        boolean bottom=rendered.isEmpty()||body.getHeight()-scroll.getHeight()-scroll.getScrollY()<dp(80);
        // Keep unchanged views, including selected text and the user's code wrapping choices.
        int common=0;
        while(common<lines.size()&&common<rendered.size()
                &&rendered.get(common).same(lines.get(common)))common++;
        if(common==lines.size()&&common==rendered.size())return;
        if(common<rendered.size()){
            body.removeViews(common,rendered.size()-common);
            rendered.subList(common,rendered.size()).clear();
        }
        for(int i=common;i<lines.size();i++){
            ChatRows.Row line=lines.get(i);
            body.addView(messageView(line));rendered.add(line);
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
        if(!visible||!online()||!screen.equals("chat")||!projects.containsKey(project)||polling||sending||tid.isEmpty())return;
        int g=generation;String id=tid,key=project,known=version;Link server=link;polling=true;
        boolean fast=fastSync;String prefix=transcript.prefix;
        net.execute(()->{
            try{
                JSONObject result=server.refresh(key,id,Collections.emptyList(),known,prefix,fast,()->g==generation);
                ui.post(()->{
                    if(g!=generation)return;
                    polling=false;
                    if(!sending){
                        if(result.optBoolean("unchanged")){
                            if(visible&&online())ui.postDelayed(refresh,refreshDelay());
                            return;
                        }
                        try{
                            if(!projects.containsKey(key))return;
                            showChat(result);
                            version=result.optString("version","");
                        }catch(Exception e){version="";info.setVisibility(View.VISIBLE);info.setText("读取会话失败");}
                        if(visible&&online())ui.postDelayed(refresh,refreshDelay());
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
    int refreshDelay(){
        return fastSync&&busy?900:2000;
    }
    Glyph stopButton(){
        Glyph button=new Glyph(this,"stop",ON,20,36,"停止当前回复",v->stopTurn());
        box(button,0xffc4322b,18);
        return button;
    }
    void paintStop(View button){
        button.setVisibility(busy?View.VISIBLE:View.GONE);
        enable(button,busy&&loaded&&!stopId.isEmpty()&&online()&&projects.containsKey(project)&&!stopping&&!sending&&!deciding);
    }
    void stopTurn(){
        if(!busy||stopId.isEmpty()||stopping||deciding||sending||!online()||!projects.containsKey(project))return;
        String key=project,id=tid,turn=stopId;
        Link server=link;int g=generation;
        stopping=true;info.setText("正在停止…");paintStatus();
        net.execute(()->{
            String failure="";
            try{
                JSONObject data=new JSONObject().put("projectId",key).put("id",id).put("stopId",turn);
                if(!server.post("stop",data).getBoolean("ok"))failure="未能确认停止，请核对会话";
            }catch(Link.Rejected e){failure=e.getMessage();}
            catch(Exception e){failure="未能确认停止，请核对会话";}
            String problem=failure;
            ui.post(()->{
                if(g!=generation||server!=link||!turn.equals(stopId))return;
                if(!problem.isEmpty()){
                    stopping=false;info.setText(problem);pop(problem);
                }
                // Only a fresh chat snapshot can confirm that the writer has exited.
                version="";paintStatus();refresh();
            });
        });
    }
    void send(){
        String content=draft.getText().toString().trim();
        List<JSONObject> files=new ArrayList<>(drafts.files(draftKey()));
        if((content.isEmpty()&&files.isEmpty())||attachments.reading||questionCard!=null||deciding||sending||busy||awaitingReceipt||!online()||!projects.containsKey(project))return;
        if(!files.isEmpty()&&!attachments.supported){pop("请更新电脑端至 0.17");return;}
        for(JSONObject file:files)if(!file.optBoolean("photo")&&!canUpload()){
            pop(followsCodex()?"请在电脑端开启项目文件上传":"请在电脑端为上传文件开启项目读写");return;
        }
        if(content.codePointCount(0,content.length())>8000){pop("单条消息最多 8000 字，请分段发送");return;}
        if(drafts.pending(draftKey())!=null){
            String key=draftKey();int g=generation;
            DraftBook.Pending pending=drafts.pending(key);
            dialog().setTitle("上次消息可能已送达").setMessage("请先核对历史记录。继续发送可能导致重复执行。")
                .setPositiveButton("仍然发送",(d,i)->{
                    if(g==generation&&pending==drafts.pending(key)&&!awaitingReceipt&&online()&&projects.containsKey(project)){
                        drafts.rejected(key);send();
                    }
                }).setNegativeButton("取消",null).show();
            return;
        }
        DraftBook.Pending attempt=drafts.begin(draftKey(),content);
        sending=true;paintStatus();draft.setEnabled(false);info.setText("正在发送…");
        String id=tid,key=project;int g=generation;Link server=link;boolean write=writable(),follow=followsCodex();
        net.execute(()->{
            boolean submitted=false;
            try{
                JSONObject data=new JSONObject().put("text",content).put("projectId",key).put("requestId",attempt.id);
                if(!follow)data.put("writable",write);
                if(!id.isEmpty())data.put("id",id);
                if(!files.isEmpty())data.put("uploads",attachments.upload(server,key,g,files));
                if(g!=generation||server!=link)return;
                submitted=true;
                String next=server.post("send",data).getString("id");
                ui.post(()->{if(g==generation){
                    delivered(next,false);
                }});
            }catch(Exception e){
              boolean uploadFailed=!submitted;
              ui.post(()->{if(g==generation){
                sending=false;draft.setEnabled(true);
                boolean rejected=uploadFailed||e instanceof Link.Rejected&&((Link.Rejected)e).status<500;
                if(rejected)drafts.rejected(draftKey());
                awaitingReceipt=!rejected&&fastSync;
                String msg=uploadFailed&&!(e instanceof Link.Rejected)?
                    ("图片单张最多 8 MB，附件合计最多 16 MB".equals(e.getMessage())?e.getMessage():"上传未完成，已保留草稿。请检查连接或重新选择附件"):
                    rejected?error(e):"未收到回执，已保留草稿";
                info.setText(msg);pop(msg);paintStatus();ping();
                if(!tid.isEmpty())ui.postDelayed(refresh,6000);
            }});}
        });
    }
    void delivered(String next,boolean recovered){
        // Discard any read started before a delayed acknowledgement arrived.
        generation++;polling=false;
        String keep=drafts.delivered(draftKey(),computers.active().draftKey(project,next),draft.getText().toString());
        sending=false;awaitingReceipt=false;busy=true;stopId="";stopping=false;
        draft.setText(keep);draft.setSelection(draft.length());draft.setEnabled(true);
        if(tid.isEmpty()){title="新对话";body.removeAllViews();}
        tid=next;rememberThread();version="";info.setText("已发送，等待回复…");
        attachments.paint();
        if(recovered)pop("已确认电脑收到消息");
        paintStatus();refresh();sidebar.refresh(true);
    }
    void back(){
        if(exiting||isFinishing()||isDestroyed())return;
        if(sheet!=null&&sheet.isShowing()){sheet.cancel();return;}
        if(sidebar!=null&&sidebar.opened){sidebar.back();return;}
        if(questionCard!=null&&!questionCard.collapsed){questionCard.fold(true);return;}
        if(screen.equals("scan")){cancelScan();return;}
        AlertDialog.Builder prompt=dialog().setTitle("是否退出并关闭轻连？")
            .setNegativeButton("取消",null)
            .setPositiveButton("退出",(d,i)->exitApp())
            .setOnDismissListener(d->{if(sheet==d)sheet=null;});
        if(connectedPage())prompt.setMessage("未发送的草稿不会保留。电脑已接收的任务会继续执行。");
        else if(screen.equals("pair"))prompt.setMessage("配对尚未完成，退出后可能需要重新配对。");
        sheet=prompt.show();
    }
    void exitApp(){
        if(exiting)return;
        exiting=true;
        Link current=connectedPage()?link:null;
        closeClient();
        if(current==null){finishAndRemoveTask();return;}
        // Give the final status a short chance to arrive before Android freezes the process.
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE);
        Runnable finish=()->{if(!isFinishing()&&!isDestroyed())finishAndRemoveTask();};
        ui.postDelayed(finish,1200);
        notifyExit(current,finish);
    }
    void notifyExit(Link current,Runnable finish){
        long seq=Link.nextPresence();
        exitNotice.execute(()->{
            try{current.notifyOffline(seq);}
            catch(Exception ignored){/* The desktop also expires missed heartbeats. */}
            if(finish!=null){
                ui.removeCallbacks(finish);
                ui.post(finish);
            }
        });
    }
    @Override public void onBackPressed(){back();}
    protected void onResume(){
        super.onResume();
        if(exiting)return;
        visible=true;startCam();
        if(connectedPage()){
            if(online())state=Connection.CHECKING;
            paintStatus();ping();
        }
    }
    protected void onPause(){
        visible=false;ui.removeCallbacks(inboxTick);ui.removeCallbacks(refresh);ui.removeCallbacks(ping);stopCam();
        if(!isFinishing()&&connectedPage()&&online()){
            Link current=link;
            long seq=Link.nextPresence();
            heartbeat.execute(()->{
                try{current.post("status",new JSONObject().put("background",true).put("presenceSeq",seq));}
                catch(Exception ignored){/* Android may suspend networking on screen lock. */}
            });
        }
        super.onPause();
    }
    void closeClient(){
        visible=false;generation++;link=null;state=Connection.OFFLINE;
        ui.removeCallbacksAndMessages(null);
        net.shutdownNow();heartbeat.shutdownNow();attachments.io.shutdownNow();
    }
    protected void onDestroy(){
        if(isFinishing()&&connectedPage()&&link!=null)notifyExit(link,null);
        closeSheet();closeClient();super.onDestroy();
    }
}
