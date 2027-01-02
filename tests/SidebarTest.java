package local.lightlink;

import android.app.AlertDialog;
import android.os.Looper;
import android.text.Spanned;
import android.text.style.*;
import android.graphics.Typeface;
import android.view.*;
import android.widget.*;
import org.json.*;
import org.junit.*;
import org.junit.runner.RunWith;
import org.robolectric.*;
import org.robolectric.annotation.Config;
import java.time.Duration;
import static org.junit.Assert.*;
import static org.robolectric.Shadows.shadowOf;

/** JVM-only Android view tests. Fixtures never make network calls or load real pairings. */
@RunWith(RobolectricTestRunner.class)
@Config(manifest=Config.NONE,sdk=34,qualifiers="w375dp-h728dp-mdpi")
public class SidebarTest {
    Main a;
    Sidebar s;
    void settle(){shadowOf(Looper.getMainLooper()).idleFor(Duration.ofMillis(350));}
    @Before public void setUp()throws Exception{
        // Config.NONE skips the app manifest, including the system back opt-in.
        org.robolectric.shadows.ShadowApplication.setEnableOnBackInvokedCallback(true);
        a=Robolectric.buildActivity(Main.class).setup().get();
        a.visible=false;
        a.link=new Link("LC1|192.168.1.10|1234|"+"a".repeat(64)+"|"+"x".repeat(43));
        a.computers=ComputerBook.empty().add(a.link);
        a.machine="书房电脑";
        a.home();
        a.state=Main.Connection.ONLINE;
        a.projects.put("a",new JSONObject().put("name","轻连"));
        a.projects.put("b",new JSONObject().put("name","商城后台"));
        JSONArray rows=new JSONArray();
        rows.put(new JSONObject().put("projectId","a").put("id","1").put("title","熄屏"));
        rows.put(new JSONObject().put("projectId","b").put("id","1").put("title","订单"));
        a.index.update(new JSONObject().put("threads",rows),a.projects.keySet());
        a.openChat("a","1","熄屏");a.draft.setText("原来的草稿");
        s=a.sidebar;s.show(Sidebar.Fold.NONE);settle();
    }
    @Test public void filterKeepsDrawerAndChat(){
        assertTrue(s.panel.getWidth()>270);
        assertTrue(s.list.getHeight()>300);
        ((View)s.scope.getParent()).performClick();settle();
        assertEquals(Sidebar.Fold.PROJECTS,s.fold);
        assertTrue(s.top.getHeight()>100);
        s.top.choices.getChildAt(2).performClick();settle();
        assertTrue(s.opened);assertSame(s,a.sidebar);assertNull(a.sheet);
        assertEquals(View.GONE,s.top.getVisibility());
        assertEquals("b",a.filter);assertEquals("a",a.project);
        assertEquals("商城后台",s.scope.getText().toString());
        assertEquals(2,s.results.getChildCount());
        s.results.getChildAt(1).performClick();settle();
        assertFalse(s.opened);assertEquals("b",a.project);assertEquals("1",a.tid);
        assertEquals("",a.draft.getText().toString());
        s.show(Sidebar.Fold.PROJECTS);settle();
        s.top.choices.getChildAt(0).performClick();settle();
        s.results.getChildAt(1).performClick();settle();
        assertEquals("原来的草稿",a.draft.getText().toString());
    }

    @Test public void backAndSearchKeepTheOriginalConversation(){
        s.search.setText("订单");settle();
        assertEquals(2,s.results.getChildCount());
        s.expand(Sidebar.Fold.PROJECTS);settle();
        a.back();settle();
        assertEquals(Sidebar.Fold.NONE,s.fold);assertTrue(s.opened);
        assertEquals("订单",s.search.getText().toString());
        s.expand(Sidebar.Fold.COMPUTERS);settle();
        assertTrue(s.bottom.getHeight()>80);
        assertSame(s,a.sidebar);assertNull(a.sheet);
        a.back();settle();a.back();settle();
        assertFalse(s.opened);assertEquals("原来的草稿",a.draft.getText().toString());
        assertNull(a.sheet);assertFalse(a.isFinishing());
    }
    @Test public void backConfirmsExitWithoutStoppingTheComputer()throws Exception{
        s.hide();settle();
        java.util.List<Runnable> notices=new java.util.ArrayList<>();
        a.exitNotice=notices::add;
        a.showChat(new JSONObject().put("messages",new JSONArray()).put("busy",true).put("stopId","active"));
        Link link=a.link;
        a.onBackPressed();settle();
        AlertDialog prompt=(AlertDialog)a.sheet;
        assertTrue(prompt.isShowing());
        assertEquals("是否退出并关闭轻连？",shadowOf(prompt).getTitle().toString());
        assertTrue(shadowOf(prompt).getMessage().toString().contains("电脑已接收的任务会继续执行"));
        prompt.getButton(AlertDialog.BUTTON_NEGATIVE).performClick();settle();
        assertFalse(a.isFinishing());assertNull(a.sheet);
        assertTrue(notices.isEmpty());
        assertEquals("原来的草稿",a.draft.getText().toString());
        assertSame(link,a.link);assertTrue(a.stop.isEnabled());assertFalse(a.net.isShutdown());
        a.onBackPressed();settle();
        ((AlertDialog)a.sheet).getButton(AlertDialog.BUTTON_POSITIVE).performClick();settle();
        assertEquals(1,notices.size());
        a.onBackPressed();settle();
        assertNull(a.sheet);
        shadowOf(Looper.getMainLooper()).idleFor(Duration.ofSeconds(1)); // No network response.
        assertTrue(a.isFinishing());assertFalse(a.visible);
        assertNull(a.link);assertFalse(a.stopping);
        assertTrue(a.net.isShutdown()&&a.heartbeat.isShutdown()&&a.attachments.io.isShutdown());
        assertNotNull(a.computers.active());
        a.onPause(); // Finishing must not queue a background ping on the closed executor.
        assertEquals(1,notices.size());
    }
    @Test public void backFoldsQuestionBeforeExitAndAllowsCancelling()throws Exception{
        s.hide();settle();
        a.showChat(phoneQuestion());
        a.onBackPressed();settle();
        assertTrue(a.questionCard.collapsed);assertNull(a.sheet);
        a.onBackPressed();settle();
        assertTrue(a.sheet.isShowing());
        a.sheet.cancel();settle();
        assertNull(a.sheet);assertFalse(a.isFinishing());assertTrue(a.questionCard.collapsed);
    }
    @Test public void listAndWelcomeAlsoConfirmExit(){
        s.hide();a.home();settle();
        a.getWindow().getDecorView().getViewRootImpl().getOnBackInvokedDispatcher()
            .getTopCallback().onBackInvoked();settle();
        assertTrue(a.sheet instanceof AlertDialog);
        a.sheet.cancel();settle();
        a.welcome();settle();
        a.onBackPressed();settle();
        assertTrue(a.sheet instanceof AlertDialog);assertFalse(a.isFinishing());
        ((AlertDialog)a.sheet).getButton(AlertDialog.BUTTON_POSITIVE).performClick();settle();
        assertTrue(a.isFinishing());
    }
    @Test public void createFromScopeAndRestoreDraft(){
        s.expand(Sidebar.Fold.PROJECTS);s.pick("b");settle();
        s.compose.performClick();settle();
        assertEquals("b",a.project);assertTrue(a.tid.isEmpty());
        assertFalse(s.opened);assertEquals("",a.draft.getText().toString());
        a.draft.setText("项目内的草稿");
        s.show(Sidebar.Fold.CREATE);settle();
        assertEquals(2,s.top.choices.getChildCount());
        s.top.choices.getChildAt(0).performClick();settle();
        assertEquals("a",a.project);assertEquals("",a.draft.getText().toString());
        s.show(Sidebar.Fold.CREATE);settle();
        s.top.choices.getChildAt(1).performClick();settle();
        assertEquals("项目内的草稿",a.draft.getText().toString());
    }
    @Test public void stopReplacesSendInPlaceUntilReplyEnds()throws Exception{
        s.hide();settle();
        JSONObject chat=new JSONObject().put("messages",new JSONArray());
        a.showChat(chat);settle();
        Glyph arrow=(Glyph)a.send;
        assertTrue(arrow.isShown()&&arrow.isEnabled());assertFalse(a.stop.isShown());
        int[] before=new int[2],during=new int[2],after=new int[2];
        arrow.getLocationOnScreen(before);
        int width=a.draft.getWidth();
        a.showChat(chat.put("busy",true));settle();
        assertFalse(arrow.isShown());assertTrue(a.stop.isShown());
        assertFalse(a.stop.isEnabled());
        a.showChat(chat.put("stopId","current"));settle();
        assertEquals("stop",((Glyph)a.stop).kind);
        assertEquals("停止当前回复",a.stop.getContentDescription());
        assertTrue(a.stop.isEnabled());assertFalse(arrow.isEnabled());
        a.stop.getLocationOnScreen(during);
        assertArrayEquals(before,during);assertEquals(width,a.draft.getWidth());
        assertEquals(a.dp(36),a.stop.getWidth());
        a.showChat(chat.put("stopping",true));settle();
        assertTrue(a.stop.isShown());assertFalse(a.stop.isEnabled());assertFalse(arrow.isShown());
        a.showChat(chat.put("busy",false));settle();
        arrow.getLocationOnScreen(after);
        assertArrayEquals(before,after);assertFalse(a.stop.isShown());
        assertTrue(arrow.isShown()&&arrow.isEnabled()&&arrow.getAlpha()>0);
        assertEquals("send",arrow.kind);
        assertEquals(a.ON,arrow.pen.getColor());
        assertEquals(a.dp(19),arrow.size);
    }
    @Test @Config(qualifiers="w320dp-h568dp-night-mdpi")
    public void stopTargetsOneTurnAndKeepsDraftUntilReleased()throws Exception{
        s.hide();settle();
        JSONObject chat=new JSONObject().put("messages",new JSONArray()).put("busy",true).put("stopId","only-this-turn");
        a.showChat(chat);settle();
        assertTrue(a.stop.isShown()&&a.stop.isEnabled());assertFalse(a.send.isShown());
        a.state=Main.Connection.OFFLINE;a.paintStatus();
        assertFalse(a.stop.isEnabled());
        a.state=Main.Connection.ONLINE;a.paintStatus();
        // Capture outgoing work without opening a connection.
        java.util.List<Runnable> sent=new java.util.ArrayList<>();
        a.net.shutdownNow();
        a.net=new java.util.concurrent.ScheduledThreadPoolExecutor(1){
            public void execute(Runnable job){sent.add(job);}
        };
        a.stop.performClick();a.stopTurn();settle();
        assertEquals(1,sent.size());assertTrue(a.stopping);
        assertFalse(a.stop.isEnabled());assertFalse(a.send.isEnabled());
        assertEquals("正在停止…",a.info.getText().toString());
        a.showChat(chat);assertFalse(a.stop.isEnabled());
        a.showChat(chat.put("stopping",true));settle();
        assertTrue(a.composer.isShown());assertFalse(a.send.isEnabled());
        a.showChat(new JSONObject().put("messages",new JSONArray()).put("busy",false));settle();
        assertFalse(a.stop.isShown());assertTrue(a.send.isEnabled());
        assertEquals("原来的草稿",a.draft.getText().toString());
        a.showChat(chat.put("stopping",false).put("stopId","next"));settle();
        assertTrue(a.stop.isEnabled());assertFalse(a.send.isEnabled());
        a.openChat("b","1","切换项目");settle();
        assertFalse(a.stop.isShown());assertEquals("",a.stopId);
    }
    @Test @Config(qualifiers="w320dp-h568dp-night-mdpi")
    public void questionCardKeepsOneStopButtonWhenInputIsHidden()throws Exception{
        s.hide();settle();
        JSONObject chat=phoneQuestion().put("stopId","active");
        a.showChat(chat);settle();
        QuestionCard card=a.questionCard;
        assertFalse(a.stop.isShown());assertFalse(a.send.isShown());
        assertTrue(card.stop.isShown()&&card.stop.isEnabled());
        card.fold(true);settle();
        assertTrue(card.stop.isShown()&&card.stop.isEnabled());
        a.showChat(chat.put("stopping",true));settle();
        assertFalse(card.stop.isEnabled());
        chat.remove("question");
        a.showChat(chat);settle();
        assertTrue(a.stop.isShown());assertFalse(a.stop.isEnabled());assertFalse(a.send.isShown());
    }
    @Test public void staleInboxCannotReplaceNewIndex()throws Exception{
        int old=a.inboxEpoch;
        a.invalidateIndex();
        a.finishInbox(a.link,old,new JSONObject().put("threads",new JSONArray()));
        assertFalse(a.index.loaded);
        a.state=Main.Connection.OFFLINE;a.paintStatus();s.refresh(true);settle();
        assertFalse(a.send.isEnabled());assertFalse(s.compose.isEnabled());
        s.results.getChildAt(1).performClick();settle();
        assertEquals(Sidebar.Fold.COMPUTERS,s.fold);assertTrue(s.opened);assertNull(a.sheet);
    }

    @Test @Config(qualifiers="w320dp-h568dp-night-mdpi")
    public void compactDarkLayoutHasRoomForChatAndSelectors()throws Exception{
        assertTrue(a.dark);
        for(int i=0;i<12;i++)a.projects.put("key"+i,new JSONObject().put("name","项目"+i));
        s.expand(Sidebar.Fold.PROJECTS);settle();
        assertTrue(s.top.getHeight()>0&&s.top.getHeight()<=s.getHeight()*2/5);
        assertTrue(s.list.getHeight()>65);
        assertTrue(s.top.canScrollVertically(1));
        s.back();settle();
        s.hide();settle();
        assertTrue(a.draft.getWidth()>120);
        assertTrue(a.send.getWidth()>30);
        String snippet="status.put(\"background\", true);";
        assertEquals(snippet,a.highlighted(snippet).toString());
        a.computers=a.computers.remember("a","1");
        JSONArray lines=new JSONArray().put(new JSONObject().put("role","me").put("text","测试"))
            .put(new JSONObject().put("role","codex").put("text","代码\n~~~java\n"+snippet+"\n~~~"));
        a.showChat(new JSONObject().put("messages",lines));settle();
        assertEquals(2,a.body.getChildCount());
        assertTrue(a.send.isEnabled());
        assertTrue(a.scroll.getHeight()>200);
    }

    TextView findText(View v,String text){
        if(v instanceof TextView&&((TextView)v).getText().toString().contains(text))return (TextView)v;
        if(v instanceof ViewGroup){
            ViewGroup group=(ViewGroup)v;
            for(int i=0;i<group.getChildCount();i++){
                TextView match=findText(group.getChildAt(i),text);
                if(match!=null)return match;
            }
        }
        return null;
    }
    @Test @Config(qualifiers="w320dp-h568dp-night-mdpi")
    public void attachmentsStayWithDraftAndShowInHistory()throws Exception{
        s.hide();settle();
        a.attachments.supported=true;
        a.projects.get("a").put("downloads",true);
        a.attachments.menu();settle();
        View menu=a.sheet.getWindow().getDecorView();
        assertNotNull(findText(menu,"发送图片"));
        assertNotNull(findText(menu,"需开启读写"));
        assertNotNull(findText(menu,"浏览和下载项目文件"));
        a.closeSheet();
        String key=a.draftKey();
        JSONObject file=new JSONObject().put("name","sample.txt").put("uri","content://test/sample");
        a.drafts.attach(key,file);a.attachments.paint();settle();
        assertNotNull(findText(a.composer,"sample.txt"));
        DraftBook next=new DraftBook();next.restore(a.drafts.snapshot());
        assertTrue(next.files("other").isEmpty());
        assertEquals("sample.txt",next.files(key).get(0).getString("name"));
        next.begin(key,"");next.delivered(key,key,"");assertTrue(next.files(key).isEmpty());
        findText(a.composer,"×").performClick();settle();
        assertTrue(a.drafts.files(key).isEmpty());
        JSONObject picture=new JSONObject().put("name","test.png").put("image","ref");
        JSONObject row=new JSONObject().put("role","me").put("text","图片").put("attachments",new JSONArray().put(picture));
        JSONObject chat=new JSONObject().put("messages",new JSONArray().put(row));
        a.showChat(chat);settle();
        assertNotNull(findText(a.body,"预览"));assertNotNull(findText(a.body,"下载"));
        row.remove("attachments");a.showChat(chat);settle();
        assertNull(findText(a.body,"下载"));
        a.attachments.pick(71);
        android.content.Intent intent=shadowOf(a).getNextStartedActivityForResult().intent;
        assertEquals(android.content.Intent.ACTION_OPEN_DOCUMENT,intent.getAction());
        assertEquals("image/*",intent.getType());
        a.attachments.saveAs(picture);
        intent=shadowOf(a).getNextStartedActivityForResult().intent;
        assertEquals(android.content.Intent.ACTION_CREATE_DOCUMENT,intent.getAction());
        assertEquals("test.png",intent.getStringExtra(android.content.Intent.EXTRA_TITLE));
    }
    @Test @Config(qualifiers="w320dp-h568dp-night-mdpi")
    public void addByKeyNeedsNoCamera()throws Exception{
        s.expand(Sidebar.Fold.COMPUTERS);settle();
        TextView add=findText(s,"添加电脑");
        assertNotNull(add);
        ((View)add.getParent()).performClick();settle();
        assertNotNull(a.sheet);assertNull(a.camera);
        View panel=a.sheet.getWindow().getDecorView();
        assertNotNull(findText(panel,"输入配对密钥"));
        assertNotNull(findText(panel,"粘贴"));
        assertNotNull(findText(panel,"局域网扫码连接"));
        findText(panel,"连接电脑").performClick();settle();
        assertNotNull(findText(panel,"完整配对密钥"));
        assertNotNull(a.link);assertNull(a.camera);
        a.closeSheet();
    }
    JSONObject phoneQuestion()throws Exception{
        JSONObject q=new JSONObject().put("title","你想先试哪一项？").put("options",new JSONArray()
            .put("随便聊聊").put("来一道逻辑推理题").put("测试代码编写能力").put("生成一张图片").put("测试联网搜索").put("给我一个随机惊喜"));
        JSONObject q2=new JSONObject().put("title","其他要求").put("options",new JSONArray());
        JSONObject request=new JSONObject().put("id","card").put("threadId","1")
            .put("questions",new JSONArray().put(q).put(q2));
        return new JSONObject().put("messages",new JSONArray()).put("busy",true).put("question",request);
    }
    @Test @Config(qualifiers="w320dp-h568dp-night-mdpi")
    public void openCodeMultipleChoicesStaySelected()throws Exception{
        s.hide();settle();
        a.projects.get("a").put("engine","opencode");
        JSONObject result=phoneQuestion();
        JSONArray qs=result.getJSONObject("question").getJSONArray("questions");
        qs.getJSONObject(0).put("multiple",true).put("descriptions",new JSONArray().put("无需准备"));
        qs.getJSONObject(1).put("custom",false).put("options",new JSONArray().put("短").put("长"));
        a.showChat(result);settle();
        QuestionCard card=a.questionCard;
        assertNotNull(findText(card,"可多选"));assertNotNull(findText(card,"无需准备"));
        card.rows.get(0).performClick();card.rows.get(2).performClick();
        card.custom.setText("还有一项");card.fold(true);card.fold(false);settle();
        assertTrue(card.rows.get(0).isSelected());assertTrue(card.rows.get(2).isSelected());
        JSONArray answer=(JSONArray)card.answers[0];
        assertEquals(3,answer.length());assertEquals(0,answer.getInt(0));assertEquals(2,answer.getInt(1));
        assertEquals("还有一项",answer.getString(2));
        card.submit.performClick();settle();assertNull(card.custom);
        findText(card,"上一题").performClick();settle();
        assertEquals("还有一项",card.custom.getText().toString());
        card.rows.get(2).performClick();assertFalse(card.rows.get(2).isSelected());
        findText(card,"跳过").performClick();settle();
        findText(card,"上一题").performClick();settle();
        assertNull(card.answers[0]);assertFalse(card.submit.isEnabled());assertFalse(card.rows.get(0).isSelected());
    }
    @Test public void phoneQuestionReplacesComposerWithoutTouchingDraft()throws Exception{
        s.hide();settle();
        JSONObject result=phoneQuestion();
        a.showChat(result);settle();
        QuestionCard card=a.questionCard;
        assertFalse(a.writable());assertFalse(a.review.isShown());assertNull(a.sheet);
        assertTrue(card.isShown());assertFalse(a.composer.isShown());
        assertEquals(6,card.rows.size());assertFalse(card.submit.isEnabled());
        card.rows.get(1).performClick();assertTrue(card.submit.isEnabled());
        assertEquals(1,card.answers[0]);assertTrue(card.rows.get(1).isSelected());
        card.custom.setText("我的答案");assertEquals("我的答案",card.answers[0]);
        assertFalse(card.rows.get(1).isSelected());
        card.rows.get(3).performClick();assertEquals("",card.custom.getText().toString());
        a.showChat(result);settle();assertSame(card,a.questionCard);assertEquals(3,card.answers[0]);
        card.submit.performClick();settle();assertEquals(1,card.page);
        card.custom.setText("请简短些");assertTrue(card.submit.isEnabled());
        card.fold(true);settle();assertTrue(card.collapsed);
        card.fold(false);settle();assertEquals("请简短些",card.custom.getText().toString());
        a.decide(card.request,true);assertFalse(a.deciding);
        result.remove("question");a.showChat(result);settle();
        assertNull(a.questionCard);assertTrue(a.composer.isShown());
        card.submit.performClick();assertFalse(a.deciding);
        assertEquals("原来的草稿",a.draft.getText().toString());
    }

    @Test @Config(qualifiers="w320dp-h568dp-night-mdpi")
    public void compactQuestionCanSkipAndGoBack()throws Exception{
        s.hide();settle();a.showChat(phoneQuestion());settle();
        QuestionCard card=a.questionCard;
        System.out.println("Card/viewport/footer/input/send/scroll "+card.getHeight()+"/"+card.getChildAt(1).getHeight()+"/"+card.getChildAt(4).getHeight()+"/"+card.custom.getWidth()+"/"+card.submit.getWidth()+"/"+a.scroll.getHeight());
        assertTrue(card.getHeight()>150);
        assertTrue(card.submit.getWidth()>30);
        assertTrue(card.custom.getWidth()>30);assertTrue(a.scroll.getHeight()>0);
        findText(card,"跳过").performClick();settle();
        assertEquals(1,card.page);assertNull(card.answers[0]);
        findText(card,"上一题").performClick();settle();assertEquals(0,card.page);
        a.openChat("b","1","其他项目");settle();assertNull(a.questionCard);
    }

    @Test public void codexReviewDoesNotDependOnFileTransfers()throws Exception{
        s.hide();settle();
        JSONObject project=a.projects.get("a").put("followsCodex",true).put("writable",false)
                .put("uploads",false).put("downloads",false);
        JSONObject request=new JSONObject().put("id","once").put("threadId","1")
                .put("kind","执行命令").put("detail","echo test");
        a.showChat(new JSONObject().put("messages",new JSONArray()).put("busy",true).put("approval",request));
        settle();
        assertEquals("跟随电脑端 Codex 配置",a.accessNote.getText().toString());
        assertFalse(a.canUpload());assertTrue(a.review.isShown());
        a.attachments.supported=true;a.attachments.menu();settle();
        View menu=a.sheet.getWindow().getDecorView();
        assertNotNull(findText(menu,"上传文件  ·  未开启"));
        assertNull(findText(menu,"需开启读写"));
        a.closeSheet();
        project.put("uploads",true);
        assertTrue(a.canUpload());assertFalse(project.optBoolean("downloads"));
        assertTrue(a.canReview());
    }
    @Test public void approvalShowsLiteralCommandAndExpiresOnChange()throws Exception{
        a.computers=a.computers.remember("a","1");s.hide();settle();
        a.projects.get("a").put("writable",true);
        JSONObject request=new JSONObject().put("id","once").put("threadId","1")
            .put("kind","执行命令").put("detail","echo **raw**");
        JSONObject result=new JSONObject().put("messages",new JSONArray()).put("busy",true).put("approval",request);
        a.showChat(result);settle();
        assertTrue(a.review.isShown());assertEquals("项目读写 · 手机审批",a.accessNote.getText().toString());
        a.review.performClick();settle();assertNotNull(a.sheet);
        View content=a.sheet.getWindow().getDecorView();
        assertNotNull(findText(content,"echo **raw**"));
        assertNotNull(findText(content,"拒绝"));
        assertTrue(findText(content,"仅允许这次").getFilterTouchesWhenObscured());
        result.remove("approval");a.showChat(result);settle();
        assertNull(a.sheet);assertNull(a.pendingReview);assertFalse(a.review.isShown());
        a.decide(request,true);assertFalse(a.deciding);
        a.projects.get("b").put("writable",true).put("approvalThread","other");
        a.paintStatus();settle();a.review.performClick();settle();
        assertEquals("b",a.project);assertEquals("other",a.tid);
        assertEquals("原来的草稿",a.drafts.get(a.computers.active().draftKey("a","1")));
    }
    @Test public void openCodeKeepsItsProjectAndAssistant()throws Exception{
        s.hide();settle();
        a.projects.put("oc",new JSONObject().put("engine","opencode").put("name","轻连 · OpenCode"));
        a.computers=a.computers.remember("oc","ses_abc");
        a.openChat("oc","ses_abc","任务");settle();
        assertEquals("给 OpenCode 发消息",a.draft.getHint().toString());
        assertEquals("",a.draft.getText().toString());
        JSONArray rows=new JSONArray()
            .put(new JSONObject().put("role","me").put("text","问题").put("turnId","msg_1"))
            .put(new JSONObject().put("role","opencode").put("text","进度").put("turnId","msg_1"))
            .put(new JSONObject().put("role","opencode").put("text","**完成**").put("turnId","msg_1"));
        a.showChat(new JSONObject().put("messages",rows).put("busy",true));settle();
        assertEquals(2,a.body.getChildCount());
        assertEquals("OpenCode",findText(a.body,"OpenCode").getText().toString());
        assertNull(findText(a.body,"Codex"));
        assertEquals("完成",findText(a.body,"完成").getText().toString());
        assertEquals("OpenCode 正在回复…",a.info.getText().toString());
        assertFalse(a.send.isEnabled());
    }

    @Test public void summaryTogglesNativeText()throws Exception{
        a.computers=a.computers.remember("a","1");s.hide();settle();
        String raw="开头\n<details><summary>验证记录</summary>**测试通过**</details>\n结尾";
        JSONArray rows=new JSONArray().put(new JSONObject().put("role","codex").put("text",raw));
        a.showChat(new JSONObject().put("messages",rows));settle();
        assertNull(findText(a.body,"测试通过"));assertNotNull(findText(a.body,"结尾"));
        ((View)findText(a.body,"验证记录").getParent()).performClick();settle();
        assertEquals("测试通过",findText(a.body,"测试通过").getText().toString());
    }
    @Test @Config(qualifiers="w320dp-h568dp-night-mdpi")
    public void activityBeforeTextAndDuringReply()throws Exception{
        a.computers=a.computers.remember("a","1");s.hide();settle();
        JSONObject prompt=new JSONObject().put("role","me").put("text","测试").put("turnId","T");
        JSONObject live=new JSONObject(prompt.toString()).put("activity",new JSONObject().put("commands",1));
        a.showChat(new JSONObject().put("messages",new JSONArray().put(live)).put("busy",true));settle();
        assertEquals(2,a.body.getChildCount());
        assertNotNull(findText(a.body,"已运行 1 条命令"));
        JSONObject reply=new JSONObject().put("role","codex").put("text","正在处理").put("turnId","T");
        JSONArray rows=new JSONArray().put(prompt).put(reply);
        a.showChat(new JSONObject().put("messages",rows).put("busy",true).put("prefix","p"));settle();
        assertNull(findText(a.body,"已运行 1 条命令"));
        JSONObject last=new JSONObject(reply.toString()).put("activity",new JSONObject().put("files",2).put("commands",12));
        a.showChat(new JSONObject().put("lastMessage",last).put("prefix","p"));settle();
        TextView counts=findText(a.body,"已编辑 2 个文件  ·  已运行 12 条命令");
        assertTrue(counts.isShown());
        assertTrue(findText(a.body,"正在处理").isShown());
        assertEquals(2,a.body.getChildCount());
    }

    @Test public void turnKeepsExpandedProgressAcrossDelta()throws Exception{
        a.computers=a.computers.remember("a","1");s.hide();settle();
        JSONArray rows=new JSONArray();
        rows.put(new JSONObject().put("role","me").put("text","测试").put("turnId","abc"));
        rows.put(new JSONObject().put("role","codex").put("text","第一步").put("turnId","abc").put("phase","commentary"));
        rows.put(new JSONObject().put("role","codex").put("text","下一步").put("turnId","abc"));
        a.showChat(new JSONObject().put("messages",rows).put("busy",true).put("prefix","same"));settle();
        assertEquals(2,a.body.getChildCount());
        assertNull(findText(a.body,"第一步"));assertNotNull(findText(a.body,"下一步"));
        View toggle=(View)findText(a.body,"任务过程").getParent();
        assertTrue(toggle.performClick());settle();
        assertTrue(findText(a.body,"第一步").isShown());
        JSONObject last=new JSONObject().put("role","codex").put("text","**已完成**").put("turnId","abc").put("phase","final_answer");
        a.showChat(new JSONObject().put("lastMessage",last).put("prefix","same"));settle();
        assertEquals(2,a.body.getChildCount());
        assertTrue(findText(a.body,"第一步").isShown());
        TextView result=findText(a.body,"已完成");
        Spanned rich=(Spanned)result.getText();
        assertEquals("已完成",rich.toString());
        assertEquals(Typeface.BOLD,rich.getSpans(0,3,StyleSpan.class)[0].getStyle());
        ViewGroup header=(ViewGroup)findText(a.body,"Codex").getParent();
        assertTrue(header.getChildAt(0) instanceof ImageView);
        assertEquals(android.graphics.Color.BLACK,((ImageView)header.getChildAt(0)).getImageTintList().getDefaultColor());
        ((View)findText(a.body,"任务过程").getParent()).performClick();settle();
        assertFalse(findText(a.body,"第一步").isShown());assertTrue(result.isShown());
        a.openChat("b","1","切换");
        assertTrue(a.disclosures.isEmpty());
    }

    @Test @Config(qualifiers="w320dp-h568dp-night-mdpi")
    public void nativeMarkdownAndCodeControls()throws Exception{
        a.computers=a.computers.remember("a","1");s.hide();settle();
        String md="## 标题\n\n- **粗体** &amp; `**字面**`\n- ~~删除~~\n\n> 引用\n\n"+
                "| 名称 | 状态 |\n|---|---|\n| 电脑 | 正常 |\n\n~~~txt\n"+"**原样**\n".repeat(20)+"~~~";
        JSONArray lines=new JSONArray().put(new JSONObject().put("role","codex").put("text",md));
        a.showChat(new JSONObject().put("messages",lines));settle();
        TextView heading=findText(a.body,"标题");
        Spanned rich=(Spanned)heading.getText();
        assertTrue(rich.toString().contains("•  粗体 & **字面**"));
        assertEquals(2,rich.getSpans(0,rich.length(),StyleSpan.class).length);
        assertEquals(1,rich.getSpans(0,rich.length(),StrikethroughSpan.class).length);
        assertEquals(1,rich.getSpans(0,rich.length(),QuoteSpan.class).length);
        assertNotNull(findText(a.body,"正常"));
        ViewGroup header=(ViewGroup)findText(a.body,"Codex").getParent();
        assertEquals(android.graphics.Color.WHITE,((ImageView)header.getChildAt(0)).getImageTintList().getDefaultColor());
        View fold=(View)findText(a.body,"20 行").getParent();
        assertTrue(fold.getWidth()>45);
        assertFalse(findText(a.body,"**原样**").isShown());
        fold.performClick();settle();
        assertTrue(findText(a.body,"**原样**").isShown());
        findText(a.body,"换行").performClick();settle();
        assertNotNull(findText(a.body,"横滑"));
        fold.performClick();settle();
        assertFalse(findText(a.body,"**原样**").isShown());
    }
}
