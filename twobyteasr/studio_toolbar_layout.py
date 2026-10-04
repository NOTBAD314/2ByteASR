"""Width-aware Studio command groups; controls keep their full hit geometry."""
from PySide6.QtCore import QRect,QSize,Qt
from PySide6.QtWidgets import QLayout,QWidget,QHBoxLayout,QSizePolicy


class CommandFlowLayout(QLayout):
    def __init__(self,parent=None):
        super().__init__(parent);self.items=[];self.setContentsMargins(12,6,10,6);self.setSpacing(8)
    def addItem(self,item):self.items.append(item)
    def count(self):return len(self.items)
    def itemAt(self,index):return self.items[index] if 0<=index<len(self.items) else None
    def takeAt(self,index):return self.items.pop(index) if 0<=index<len(self.items) else None
    def expandingDirections(self):return Qt.Orientations()
    def hasHeightForWidth(self):return True
    def heightForWidth(self,width):return self._arrange(QRect(0,0,width,0),False)
    def minimumSize(self):
        # Each group can wrap its controls when the whole group no longer fits.
        result=QSize()
        for item in self.items:result=result.expandedTo(QSize(min(320,item.minimumSize().width()),item.minimumSize().height()))
        l,t,r,b=self.getContentsMargins();return result+QSize(l+r,t+b)
    def sizeHint(self):return QSize(sum(i.sizeHint().width() for i in self.items)+40,self.heightForWidth(1800))
    def setGeometry(self,rect):super().setGeometry(rect);self._arrange(rect,True)
    def _arrange(self,rect,apply):
        l,t,r,b=self.getContentsMargins();area=rect.adjusted(l,t,-r,-b)
        x=area.x();y=area.y();row_height=0
        for item in self.items:
            size=item.sizeHint();width=min(size.width(),max(1,area.width()))
            height=item.heightForWidth(width) if item.hasHeightForWidth() else size.height()
            if x>area.x() and x+width>area.right()+1:
                x=area.x();y+=row_height+self.spacing();row_height=0
            if apply:item.setGeometry(QRect(x,y,width,height))
            x+=width+self.spacing();row_height=max(row_height,height)
        return y+row_height+b-rect.y()


def install_command_groups(page,parent_layout,old_layout,transport_start,view_start):
    """Keep editing / transport / view intact when space allows, wrap otherwise."""
    bar=QWidget();bar.setObjectName('studioTimelineCommandBar')
    bar.setSizePolicy(QSizePolicy.Preferred,QSizePolicy.Preferred)
    flow=CommandFlowLayout(bar);groups=[];current=[]
    while old_layout.count():
        item=old_layout.takeAt(0);widget=item.widget()
        if widget is None:continue
        if widget in (transport_start,view_start) and current:groups.append(current);current=[]
        if not widget.isHidden():current.append(widget)
    if current:groups.append(current)
    for index,widgets in enumerate(groups):
        group=QWidget(bar);group.setObjectName('timelineCommandGroup'+str(index))
        # Individual flow is an emergency fallback below a group's natural width.
        inner=CommandFlowLayout(group);inner.setContentsMargins(0,0,0,0);inner.setSpacing(4)
        for widget in widgets:inner.addWidget(widget)
        flow.addWidget(group)
    parent_layout.removeItem(old_layout);old_layout.deleteLater();parent_layout.insertWidget(0,bar)
    page._timeline_command_bar=bar;page._timeline_command_groups=groups
    page._timeline_command_layout=flow
