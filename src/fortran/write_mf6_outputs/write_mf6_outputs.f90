program write_mf6_outputs
  ! -- modules
  use utilsmod, only: i4b, mxslen, open_file, logmsg, errmsg, getwords, ta
  use mf6_post_module, only: tPostSol, mf6_post_init_top, mf6_post_write, &
    gncol, gnrow, gnlay, gxmin, gymin, gcs, sdate, r8nodata
  !
  implicit none
  !
  ! -- locals
  type(tPostSol), dimension(:), allocatable :: postsol
  character(len=mxslen) :: f, s, top
  character(len=mxslen), dimension(:), allocatable :: sa
  integer(i4b) :: iu, i, npost
! ------------------------------------------------------------------------------
  !
  if (command_argument_count() /= 1) then
    call errmsg('Usage: write_mf6_outputs <inp>')
  end if
  call get_command_argument(1, f)
  !
  call open_file(f, iu, 'r')
  read(iu,*) gncol, gnrow, gnlay, gxmin, gymin, gcs
  read(iu,*) sdate
  read(iu,'(a)') top
  read(iu,*) r8nodata
  read(iu,*) npost
  !
  call mf6_post_init_top(top)
  !
  allocate(postsol(npost))
  do i = 1, npost
    call logmsg('***** Reading solution '//ta((/i/))//'/'//ta((/npost/))//'...')
    read(iu,'(a)') s
    sa = getwords(s)
    call postsol(i)%init(sa)
  end do
  close(iu)
  !
  call mf6_post_write(postsol)
  !
  do i = 1, npost
    call postsol(i)%clean()
  end do
  !
end program
