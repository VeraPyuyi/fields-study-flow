# Four places on a circular fence / 环形栅栏上的四个位置

Put labels from 1 through m in four slots on a ring; equal labels are allowed. A plus means the label in this slot is at most the next label, and a minus reverses that inequality. The fourth sign compares slot 4 with slot 1.
设四个位置绕成一圈，每处填 1 到 m，可重复。正号表示本位置的数不大于下一位置，负号反过来；最后一个符号比较位置 4 与位置 1。

For +-+-, slots 1 and 3 are both below slots 2 and 4. For ++--, slot 1 is below slots 2 and 4, which are both below slot 3.
在 +-+- 中，位置 1、3 都不高于位置 2、4；在 ++-- 中，位置 1 最低，位置 3 最高，位置 2、4 的相对大小不限。

The table gives exact counts for these two finite examples, by checking all m^4 labelings against the four inequalities. An example at m=2 or m=3 is not a proof for general m or other orientations.
表格用四条不等式检查全部 m^4 个填法，得到这两个有限例子的精确计数。m=2 或 m=3 的检查不等于对任意 m 或任意方向的证明。

Source for the general circular-fence setting and identity: Pyuyi Chufeng Huang, arXiv:2607.22767v2, Theorem 4.3 and Example 4.7. This teaching table is a separate finite check.
